#!/bin/bash
# Dedicated Debian 13 server with static addressing. Run from a trusted local console.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
app=/opt/gatebykey
state=/var/lib/gatebykey
units=/etc/systemd/system
files=(__init__.py node.py selfhost.py secure.py policy.py vision.py provider_catalog.py provider_data.py plan_data.py media.py transport.py signing.py executor.py local_policy.py ledger.py usd.py diagnostics.py openbao.py)

stage() {
    local prefix="$1" f
    install -d -m755 "$prefix$app/gate_connector" "$prefix/etc/gatebykey"
    if [[ -n "$prefix" ]]; then install -d -m755 "$prefix$units"; fi
    for f in "${files[@]}"; do
        install -m644 "gate_connector/$f" "$prefix$app/gate_connector/$f"
    done
    install -m644 system/gatebykey{,-guard,-watch,-backup}.service system/gatebykey-{watch,backup}.timer "$prefix$units/"
    install -m644 system/{guard.nft,network.py,netcheck.py,maintenance.py} VERSION "$prefix$app/"
    install -m700 setup.sh "$prefix$app/setup.sh"
}

console_only() {
    test "$EUID" = 0
    test -z "${SSH_CONNECTION:-}${SSH_CLIENT:-}${SSH_TTY:-}"
    [[ "$(tty)" =~ ^/dev/tty(S)?[0-9]+$ || "$(tty)" =~ ^/dev/hvc[0-9]+$ ]]
}

pending=/run/gatebykey-lock-pending
serialize() {
    exec 9>/run/gbk-maintenance.lock
    flock -x 9
}
cancel_lock() {
    if [[ -f "$pending" ]]; then
        systemctl stop gatebykey.service gatebykey-guard.service
        if /usr/sbin/nft list table inet gbk_node &>/dev/null; then
            /usr/sbin/nft delete table inet gbk_node
        fi
        rm -f -- "$pending"
        echo 'Trial ended. SSH settings were not changed.'
    fi
}

case "${1:---plan}" in
--plan)
    echo 'Plan only. No changes.'
    echo '1. On a new dedicated Debian 13 VDS, install the node and generate its identity.'
    echo '2. Enroll the node, verify its public key and install local permissions.'
    echo '3. From an independent recovery console only, explicitly enable the firewall.'
    echo 'New incoming connections and forwarding will be blocked for a three-minute trial.'
    echo 'Use --confirm-lock on the recovery console to persist and mask SSH.'
    echo 'Before locking, configure exact HTTPS and DNS addresses with --network.'
    ;;
--stage)
    # Package preview only, always in a new directory.
    test "$#" -eq 2
    test -n "$2"
    mkdir -m700 -- "$2"
    stage "$(realpath -- "$2")"
    ;;
--install)
    test "$EUID" = 0
    . /etc/os-release
    [[ "$ID" = debian && "$VERSION_ID" = 13 ]]
    for f in "$app" "$state" /etc/gatebykey "$units/gatebykey.service" "$units/gatebykey-guard.service"; do
        if [[ -e "$f" || -L "$f" ]]; then echo "Refusing to overwrite $f"; exit 1; fi
    done
    if getent passwd gatebykey >/dev/null || getent group gatebykey >/dev/null; then
        echo 'A gatebykey account already exists. This installer is for a fresh machine.'
        exit 1
    fi
    apt-get update
    apt-get install -y --no-install-recommends python3 python3-nacl nftables ca-certificates unattended-upgrades age openssh-client
    useradd --system --user-group --no-create-home --home-dir "$state" --shell /usr/sbin/nologin gatebykey
    install -d -o gatebykey -g gatebykey -m700 "$state"
    stage ""
    systemctl daemon-reload
    /usr/sbin/nft -c -f "$app/guard.nft"
    printf '%s\n' '{"dns":[],"https":[],"https_hosts":["gatebykey.com"]}' > /etc/gatebykey/network.json
    chmod 600 /etc/gatebykey/network.json
    cd "$app"
    runuser -u gatebykey -- /usr/bin/python3 -EsB -m gate_connector.selfhost node-key
    echo 'Installed. Firewall and connector have not been started. Complete enrollment first.'
    ;;
--network)
    test "$EUID" = 0
    /usr/bin/python3 -IB "$app/netcheck.py" apply
    echo 'Firewall file prepared. An already active table was updated atomically.'
    ;;
--lock)
    console_only
    serialize
    test ! -f /etc/gatebykey/recovery.hold
    test ! -e /opt/.gatebykey-pending
    test ! -f "$pending"
    if systemctl is-enabled --quiet gatebykey-guard.service; then echo 'Guard already enabled. Review recovery steps.'; exit 1; fi
    test -s "$state/node.json" && test -s "$state/node.key" && test -s "$state/runtime/journal.db" || exit 1
    for service in firewalld ufw; do
        if systemctl is-active --quiet "$service"; then echo "Existing firewall manager: $service"; exit 1; fi
    done
    if /usr/sbin/nft list table inet gbk_node &>/dev/null; then echo 'Firewall already active'; exit 1; fi
    ( cd "$app"; runuser -u gatebykey -- /usr/bin/python3 -EsB -m gate_connector.selfhost check )
    echo 'This blocks inbound TCP/UDP and forwarding for three minutes pending local confirmation.'
    read -r -p 'Confirm static addressing and tested recovery console by typing LOCK-VDS: ' confirm
    test "$confirm" = LOCK-VDS
    /usr/bin/python3 -IB "$app/netcheck.py" apply
    systemctl stop gatebykey-cancel.timer 2>/dev/null || true
    systemd-run --quiet --collect --unit=gatebykey-cancel --on-active=180s --timer-property=AccuracySec=1s \
        /bin/bash "$app/setup.sh" --cancel-lock
    touch "$pending"
    trap 'cancel_lock' ERR
    systemctl start gatebykey-guard.service gatebykey.service
    for _ in {1..35}; do
        if [[ -f "$state/runtime/ready" ]] && systemctl is-active --quiet gatebykey.service; then break; fi
        sleep 1
    done
    test -f "$state/runtime/ready"
    systemctl is-active --quiet gatebykey.service
    trap - ERR
    echo 'Trial running. After verifying access, use --confirm-lock within three minutes or the trial rolls back.'
    ;;
--cancel-lock)
    test "$EUID" = 0
    serialize
    cancel_lock
    ;;
--confirm-lock)
    console_only
    serialize
    test -f "$pending"
    systemctl is-active --quiet gatebykey-cancel.timer
    systemctl is-active --quiet gatebykey.service
    test -f "$state/runtime/ready"
    /usr/bin/python3 -IB "$app/netcheck.py" watch
    systemctl is-active --quiet gatebykey-cancel.timer
    test -f "$pending"
    if ! systemctl enable gatebykey-guard.service gatebykey.service ||
       ! systemctl enable --now gatebykey-watch.timer; then
        systemctl disable --now gatebykey-watch.timer || true
        systemctl disable gatebykey-guard.service gatebykey.service || true
        cancel_lock
        exit 1
    fi
    # From here the guard is persistent. If masking fails keep protection on.
    rm -f -- "$pending"
    systemctl stop gatebykey-cancel.timer 2>/dev/null || true
    for unit in ssh.socket ssh.service; do
        if systemctl cat "$unit" &>/dev/null; then systemctl mask --now "$unit"; fi
    done
    echo 'Persistent protection active. Verify reboot and recovery console.'
    ;;
*)
    echo 'Usage: bash setup.sh [--plan | --stage NEW_DIR | --install | --network | --lock | --confirm-lock | --cancel-lock]' >&2
    exit 2
    ;;
esac
