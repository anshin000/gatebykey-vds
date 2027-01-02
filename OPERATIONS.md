# Operating a dedicated node

## Waiting for requests

The `run` service signs a pull with up to 10 seconds of waiting time. An idle relay can answer as soon as a job arrives. The outbound HTTPS request uses the existing timeout and requires no inbound port. The `once` command still asks for immediately available work and exits. The local `check` command does not contact the relay.

An older relay or a busy waiting pool may answer immediately with an empty queue. The service then sleeps for three seconds. A full wait incurs no extra idle sleep. Transient transport failures keep the existing retry backoff. A pull timeout never authorizes a second provider call. If the result is uncertain, check the journal before taking action.

Run host commands from a tested recovery console as root. Use protected local storage. Never paste secrets into shell arguments, issue reports or remote logs. Test with synthetic data before enrolling real accounts.

## Verify the release

The release format is a ZIP rooted at `gatebykey-vds/`, plus a detached OpenSSH signature over its exact bytes. Automatic GitHub source archives are not this format. Get the Ed25519 public key and its fingerprint through independent trusted channels. For a self-build, sign the reviewed ZIP on an offline release machine with `ssh-keygen -Y sign -f SIGNING_KEY -n gatebykey-vds release.zip`. Only transfer the public key, ZIP and signature to the VDS. No signing key is bundled.

```sh
cd /root/release
umask 077
ssh-keygen -lf release.pub
# Stop unless the fingerprint matches the independent record.
printf 'gatebykey ' > allowed
cat release.pub >> allowed
ssh-keygen -Y verify -f allowed -I gatebykey -n gatebykey-vds -s release.zip.sig < release.zip
```

Stop on failure. Only after successful verification extract into a new directory with `python3 -m zipfile -e release.zip unpacked`. Review the sources. Follow the [installation steps](INSTALL.md) and pin the trusted key with `install -m644 /root/release/release.pub /etc/gatebykey/release.pub` after installation. Keep all release inputs root-owned and protected against modification. Never replace the pin using a file from a routine update. Record the version and release digest separately to avoid unintended downgrades. Signing authenticates bytes, not release freshness.

## Network and alerts

The application IP or CIDR in the gateway controls who may submit. The VDS has a separate outbound policy. It polls GateByKey over HTTPS and contacts an approved provider directly. Neither the relay nor a checkout URL can add an allowed destination. The firewall restricts the service UID to resolver IPs and HTTPS addresses. Other host users have their own permissions. Shared IPs may serve unrelated names. Application origin and TLS verification still apply.

At boot the guard compares the on-disk rules to the cached plan before loading them and checks live rules immediately afterwards. A mismatch before loading triggers a restrictive fallback and a failed service. Review the error at the console. After correcting the root configuration and reapplying the approved plan, reboot from the console to retest the boot path. If local files are untrustworthy, rebuild instead.

Only explicitly listed `https_hosts` that match the gateway or active grants are resolved for automatic updates. Dynamic addresses must be public unicast. Unused approved hosts emit `GBK_DYNAMIC_HOST_NO_GRANT` and grant no network access. For manual pins, all current answers must already be approved. A timer checks about every five minutes. The systemd connector dials dynamic destinations from the verified per-host snapshot in `/run/gatebykey-routes.json` so a second DNS answer cannot drift from the firewall. TLS still verifies the original hostname. A missing dynamic route blocks the connection. New addresses may be blocked until refresh. Resolution failure retains the previous table. Remove stale manual pins yourself. Check the DNS resolver, compare answers with your approved endpoints and run `bash /opt/gatebykey/setup.sh --network` after editing configuration. Do this before switching to a new provider. Startup, live verification and refresh share an exclusive network lock. External firewall managers must remain disabled. If a persistence step fails, the updater attempts to restore the prior approved files and rules (`GBK_NETWORK_ROLLED_BACK`). On `GBK_NETWORK_RECOVERY_REQUIRED` or abrupt power loss compare the root configuration with the independent record, reapply `--network`, verify the table and restore service from the console. The timer never approves changes to an already cached operator configuration on its own.

A recent `runtime/ready` timestamp indicates the last successful poll. It is cleared on polling failure, service stop and restart. Alarm on a failed or inactive unit, repeated service starts or a marker more than 60 seconds old. Alarm on a missing marker even with an active unit after the initial startup window. Check the journal and queue independently. A poll cannot demonstrate that a provider will accept a future operation. If `GBK_ISOLATED_CHECK_UNAVAILABLE` appears, check support for network namespaces and nftables on your dedicated VM.

Monitor these commands through your console or existing monitoring system. The package does not send notifications.

```sh
systemctl status gatebykey gatebykey-guard gatebykey-watch.timer
journalctl -u gatebykey -u gatebykey-watch.service --since today
python3 -IB /opt/gatebykey/netcheck.py verify
```

* `GBK_FIREWALL_DRIFT` stops the connector when the periodic check detects mismatched live rules. Verify the root-owned config and investigate other firewall managers. Reapply the approved plan, verify it, then restart the connector. Monitoring is periodic and cannot protect against root.
* `GBK_NETWORK_CHECK_FAILED` needs a resolver, address and local grant review. Inspect failed timer runs even if the connector still works.
* `relay_connection`, `relay_dns` and `relay_busy` retry polling with a bounded delay of 3–60 seconds. A refused enrollment, certificate failure or local configuration error requires operator review. Check ownership and paired files. Never disable TLS verification.
* `credential_unavailable` occurs before reservation. `provider_result_unknown` and `journal_commit_unknown` require reconciliation. On journal errors stop processing and recover the original journal. Never create an empty one for an existing identity.

### Rejected requests

The VDS writes one line to stderr for each local refusal. For example, when the last call has already been reserved, the connector emits

```json
{"event": "request_rejected", "reason": "quota_exhausted"}
```

On a dedicated node run `journalctl -u gatebykey.service -o cat --grep=request_rejected`. For a user service run `journalctl --user -u 'gatebykey-*.service' -o cat --grep=request_rejected`. The journal supplies the timestamp and unit. Only the event name and an [allowlisted reason](gate_connector/diagnostics.py) enter the line. There is no actor identity, key, request ID, body, model, URL or exception text. The service manager controls retention and rate limiting. A broken log sink can lose events. Forward them independently if retention matters.

Update alerts for `signed_operation_rejected`, `credential_unavailable`, `journal_unavailable`, `budget_missing_history` and `budget_exhausted` to read the **reason** on `request_rejected`. Wire statuses remain coarse. In particular, call and money limits both return `quota_exhausted`.

* `malformed_packet`, `grant_unavailable`, `signed_operation_rejected` and `policy_denied` cover envelope, grant, signed intent and local input checks.
* `conflict`, `duplicate_completed` and `duplicate_unknown` prevent another dispatch. A cached successful reply generates no rejection.
* A pre-dispatch denial consumes no call or money. A provider timeout after dispatch is `provider_result_unknown`. Preserve the reservation. A rejected generation after the estimate call retains the existing reservation even though the paid submission was blocked.

The log covers requests that reach this connector. Upstream rejections, human approvals and provider-side failures need separate records. Run [the offline denial tests](tests/test_denial_log.py) with `python3 -B -m unittest discover -s tests -p test_denial_log.py -v`.

### USD budgets

Budgets are opt-in. The internal key here is the **application signing key**. All its active grants in one node journal must have identical USD caps, even across providers. Different keys have separate balances. Multiple bearer tokens using one signer share its allowance. Independent VDS journals cannot enforce a global cap. Call limits remain per account.

For text chat, put the following two fields into the [local grant](gate_connector/chat.example.json) before `trust`. For [Free registration](FREE.md), save this object as the file passed to `--usd-budget`. Replace the model and both synthetic rates with values you have verified. This example allows up to $0.10 per request, $2 over any 24 hours, $20 over any 30 days and $50 in total.

```json
{
  "usd_budget": {"per_request": "0.10", "per_24h": "2", "per_30d": "20", "total": "50"},
  "usd_rates": {
    "replace-with-provider-model": {"input_per_million": "1.50", "output_per_million": "6"}
  }
}
```

Use at least one cap. Supply positive decimal strings in USD with up to six fractional digits. Every approved chat model needs its own input and output prices in USD per million tokens. A budgeted chat grant rejects vision. Rates come from the local grant and never from the agent request. Check prices regularly and re-authorize changed grants. Editing a policy in place can invalidate its credential binding.

* **Text chat.** The node reserves twice the UTF-8 request size plus 2,048 units at the input rate and the requested maximum tokens at the output rate. It rounds the sum up to a microdollar. Completed calls use reported token counts at the configured rates. A timeout or incomplete commit keeps at least the reservation. `usd_estimate_exceeded` signals a higher metered amount and that amount counts toward further requests. Estimates cannot guarantee the provider’s invoice. Review special fees, tiers and provider-side limits.
* **ContentGenerator.** Set only `usd_budget`. The node reserves the signed USD quote, checks a fresh estimate before submission and retains the existing credit limits. Higher reported credit usage increases the local estimate proportionally. Read-only operations still use the call quota.
* **USD checkout.** Set only `usd_budget` alongside the existing payment controls and allow only `["USD"]`. The node counts the attempted order value. This does not measure processing fees or confirm payment. For other currencies use `max_total_minor` per currency. There is no currency conversion.

Use the [console helper](#grants-orders-and-reconciliation) and run `node_admin budget ACCOUNT_UUID` to see the key’s configured limits and remaining USD. A result of `null` means the grant has no USD budget. The node records integer microdollars alongside the existing attempts in SQLite. Reservation and call accounting share one write transaction. Keep the whole journal through restore and rotation. A new signer gets a separate budget. Reissuing an account still preserves its call history.

Reasons `usd_per_request`, `usd_per_24h`, `usd_per_30d` and `usd_total` identify the binding limit. `usd_history` blocks use when the clock moves behind a reservation or an active account has attempts with missing cost history. Check the clock and restore a complete backup. For previously unpriced grants, reconcile old usage and authorize a fresh account and signer with the remaining allowance. Never delete the journal to reset a limit.

Run [the key budget tests](tests/test_usd_budget.py) with `python3 -B -m unittest discover -s tests -k usd -v` on Linux.

### What to check when an event appears

Use the event code and local records. Keep request bodies, credentials and provider URLs out of logs.

| Event | First check |
| --- | --- |
| `relay_refused` | Check the reported HTTP status against the node's enrollment and active grant. For example, confirm the node is still enrolled after a 403. |
| `relay_certificate_invalid` | Check the node clock and trusted CA bundle. Keep certificate verification enabled. |
| `budget_exhausted` | Compare the proposed amount with the remaining allowance for this account and currency. The node rejected this attempt before sending it. |
| `budget_missing_history` | Check the journal backup for earlier attempts without an amount or currency. The node cannot compute the balance. Preserve the journal and investigate before resuming. |
| `provider_result_unknown` | Look up the original request in provider records and follow [reconciliation](#grants-orders-and-reconciliation) for a checkout. A provider may have acted. Keep the reservation and avoid a second submission. |

The relay checks are in [node.call](gate_connector/node.py). The budget checks run in
[`_reserve`](gate_connector/executor.py) before dispatch. The same module's `execute`
reports an uncertain provider result if `_send` fails after reservation.

## Grants, orders and reconciliation

Define a console helper for the commands below.

```sh
node_admin() {
    (cd /opt/gatebykey && runuser -u gatebykey -- /usr/bin/python3 -EsB -m gate_connector.selfhost "$@")
}
node_admin pending
node_admin pending --history
```

Stop the service before changing grants. Revoke in the project, run `node_admin revoke ACCOUNT_UUID` and rotate the old provider credential. Re-authorize with `trust` as in the [installation guide](INSTALL.md#4-authorize-one-provider). Check both local grant files, run `node_admin check`, reapply network approval and start the service. When the last grant is removed, leave it stopped. Clean up obsolete manual addresses. A request already in flight may have reached the provider. Reissuing the same account UUID retains all attempts and quota consumption. A different UUID starts a distinct quota. Back up after changes. If a revoke is interrupted, keep the service stopped and repeat it for the same ID. It removes any remaining half of a grant. A missing file emits an event.

The preflight check accepts SQLite user_version 0 with the original attempts table and the known additive tables. Unknown versions, incompatible columns and unexpected statuses block activation. Preserve the journal and use a compatible release rather than resetting it. A failure to commit a provider result retains the original uncertain reservation. Reconciliation cannot reconstruct missing historical amounts.

The optional payment field `"max_total_minor": {"EUR": 10000}` caps the lifetime value of attempted checkouts per account and currency. Provide an integer limit for each allowed currency. Every reservation counts, including uncertain or reconciled outcomes. This bounds requests, not actual spending or settled revenue. Keep independent provider limits. Legacy grants without this field retain their per-order and count limits. Missing legacy order amounts block new reservations when the cumulative limit is enabled. Reconcile history and issue a new, conservatively budgeted grant in that case. Remove unsupported fields before reverting to older code.

Stripe takes an integer in the currency's minor unit. Leave its callback field empty. BetaTransfer requires an HTTPS callback and this adapter accepts only the two-decimal currencies in [local_policy.py](gate_connector/local_policy.py). Confirm your merchant contract, precision and test environment before use. Validate webhooks independently in the payment system. A created checkout link does not establish payment.

Keep one immutable ID per intended operation. After a lost acknowledgement the node can return the same cached successful reply for the identical packet before expiry. The permanent reservation prevents a repeat provider call even after the cache expires. A different ID is a new operation. Freeze retries when an outcome is uncertain. Look up the original order in the payment system and the provider's records. Never assume a timeout means failure. For chat, review provider usage. Keep evidence outside the journal. Record a conclusion only if verified.

```sh
node_admin reconcile ACCOUNT_UUID JOB_ID confirmed --evidence /path/to/private-proof --verified
```

Use a nonempty file readable by the service account, up to 1 MiB. Only a digest is stored. `confirmed` means the requested operation occurred. `not-created` requires affirmative evidence of absence. Neither resets quota or permits reusing the ID. Unknown historical entries without order metadata require manual verification. For a new operation, require fresh application approval after reconciliation.

For optional automated import, provision a separate independent verifier. Install its 64-character hex Ed25519 public key as root-owned `/etc/gatebykey/reconciliation.pub` (0644). Pin it separately after restore. The verifier must check the actual provider record and sign an offline payment reconciliation using the `reconciliation` scope. See [ledger.automatic](gate_connector/ledger.py) for exact fields and [tests](tests/test_lifecycle.py) for examples. The operator can use `node_admin apply-receipt FILE` or atomically place a service-readable file (up to 8192 bytes) in `/var/lib/gatebykey/runtime/receipts/` with the extension `.json`. A successful import consumes the file. Inspect `.rejected` locally. No inbound port is required. Without that pin, automatic import is disabled. Neither the application key nor the node key is accepted for reconciliation. This node ships no receipt producer or automatic provider lookup.

Automatic import takes ownership of each submitted JSON file by renaming it in the inbox. Write to a temporary file outside the inbox on the same filesystem and rename only after closing it. Use regular files with one link. Do not rely on the submitted filename after import. A failed storage operation can leave a renamed file for a later poll.

Before an update, pause submissions and drain replies as well as running jobs. This version ties cached replies to the exact grant and encrypted credential file. It cannot replay cached answers from earlier builds. The original reservations remain in force. A missing reply requires reconciliation, never an automatic retry with a new order ID.

## Backup and update

Pause new submissions and drain the queue first. Do not edit grants concurrently. Reconcile outstanding receipts. Generate an age identity offline and keep it separate from the VDS and encrypted archives. Install **only its public recipient** in `/root/recovery.pub`. Store the backup and its authenticated SHA-256 record independently off the node. Test decryption and restore before relying on the backup.

```sh
maintenance() {
    /usr/bin/python3 -IB /opt/gatebykey/maintenance.py "$@"
}
recipient=$(cat /root/recovery.pub)
maintenance grant-digest
maintenance backup --recipient "$recipient" --backup /root/checkpoint.age
maintenance upgrade /root/release/release.zip --recipient "$recipient" --backup /root/pre-update.age
maintenance rollback --recipient "$recipient" --backup /root/pre-rollback.age
```

Record the last line from `maintenance grant-digest` independently after enrollment and every grant change, including revocation. Protect this record against rollback and keep it outside the backup. It covers the exact policy and sealed files. A re-encrypted credential changes this value. Never derive the expected digest from the restored archive. If you have no trustworthy current record, keep the restore isolated and re-enroll a new identity with fresh credentials instead.

These are separate operations. Choose a new path every time. Backup briefly stops the connector and encrypts the node key, enrollment, policies, sealed credentials, journal and network configuration. It excludes the OS, signing pin, systemd overrides and external monitoring. Keep a separate trusted build. Maintain enough free disk for the backup and both code versions. Rehearse restore regularly and after material changes.

For opt-in scheduled backups, mount a separate, encrypted-at-rest backup destination at `/mnt/gatebykey-backup` (root-owned, 0700). Copy the public age recipient to `/etc/gatebykey/backup.recipient` as root. Test `systemctl start gatebykey-backup.service` and verify decryption on a separate system. Enable with `systemctl enable --now gatebykey-backup.timer`. It runs around 03:20 UTC daily, including missed runs. This briefly stops a running service. Backup and update take the same exclusive maintenance lock. A concurrent operation fails with `GBK_MAINTENANCE_BUSY`. If restarting a previously running node does not produce a successful poll, the backup job reports `GBK_BACKUP_RESTART_FAILED`. Investigate and restore availability even when an archive was written. Choose a maintenance window, pause submission externally and monitor `journalctl -u gatebykey-backup.service` and backup freshness. Protect independent digests, storage retention and immutable off-site copies separately. Missing mounts, pending receipts or maintenance conflicts fail the backup. A writable mount alone cannot protect history against a compromised host.

For migration from the original source preview, verify and unpack the new archive first. Ensure Debian packages `age` and `openssh-client` are installed. Pin the verified key and use `python3 -IB /root/release/unpacked/gatebykey-vds/system/maintenance.py upgrade /root/release/release.zip --recipient "$recipient" --backup /root/pre-migration.age` while the old guard and connector are active. Update obsolete policies and DNS pins before migration.

Update verifies the signature, stages the build, saves the previous code and units, and takes a backup. A new node must pass checks and poll successfully. A failed switch attempts to restore the previous version. Verify service status and the firewall after either outcome. Local rollback swaps code only and needs a compatible journal. The original preview lacks the maintenance command and timer, so use the verified external script again after rolling back to that version. A pending update keeps the prior code and units in a root-only directory. A separate digest in `/etc/gatebykey` binds file names, modes and contents to the snapshot before switching. Recovery and local rollback reject altered images and validate the journal before starting. This detects local inconsistency within a trusted host. It cannot authenticate a host after a root compromise. Older rollback images without a digest require a verified release archive. During replacement a systemd condition prevents starting mixed versions. On interruption keep traffic paused. Use the independently verified external script with `recover-update` from the recovery console, then inspect the service, guard and timers. Recovery repeats the prior image installation without replacing the journal. If the recovery image cannot be trusted, recover from trusted media.

## Restore to a clean VDS

Fence the old node first. Stop submissions. Use a fresh independent Debian 13 installation and the same verified release or a tested compatible build. Run `--install` without pairing or enabling the guard. Use an isolated console with temporary protected access to the recovery identity (root, mode 0600). Retrieve the expected archive digest and node public key from independent records.

```sh
maintenance restore /root/checkpoint.age --identity /run/recovery-key --sha256 EXPECTED_DIGEST
node_admin show
node_admin pending --history
```

If interrupted after staging, run `maintenance resume-restore` to complete the atomic directory exchange and validation. This keeps the hold in place. If no staging record exists, inspect the clean target and restart restore from the trusted backup. Check the public identity, locally approved grants, revocations, quotas, payments since the checkpoint and current network settings. A stale copy can re-enable obsolete grants or lose reservations. Keep the node offline if any gap remains. Invalidate old queued jobs and revoke stale permissions before allowing new submissions. Recover the latest consistent state or issue a fresh identity and grants if the original cannot safely resume. Never run two copies with the same identity. A suspected compromise requires credential rotation.

```sh
maintenance approve-restore --verified-node EXPECTED_NODE_PUBLIC_KEY --grants-sha256 CURRENT_GRANT_DIGEST --reconciled
```

Approval requires a stopped service and a recovery hold. It checks the node identity and the independent current grant digest. It refuses to release the hold if the restored journal has unresolved payment attempts or unknown legacy entries without an operation type. Resolve them using `node_admin reconcile` with independent evidence. Known chat attempts retain their quota reservations without blocking recovery. The journal cannot reveal payments made after the backup. Compare the entire gap with external records before acknowledging reconciliation. Remove temporary decryption material, pin the release key independently, then repeat network configuration, trial, confirmation and [reboot checks](INSTALL.md#7-check-the-first-reboot). Verify previous order IDs remain reserved using synthetic data on an isolated rehearsal.

## Before using live credentials

- Assign an operator for host patching, the protected console, independent alerts and credential rotation. Keep the public release key and expected identity in independent records.
- Establish provider-side spending limits, an independently verified payment callback and an incident plan for outstanding orders. Confirm the application cannot replace the reconciliation pin.
- Check reboot and console access with the final network policy. Exercise an interrupted release and a separate backup restore. Compare every grant against current revocations before resuming.
- Monitor last successful polling, pending decisions and off-site checkpoint age. Schedule recurring restore exercises and test provider sandbox responses against the deployed client.
