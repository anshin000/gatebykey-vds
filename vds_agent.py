"""One private self-hosted node per binding. Run over authenticated SSH or on the owner VDS."""

import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import sys
import time
from uuid import UUID

from gate_connector import node, selfhost
from gate_connector.secure import open_credentials, seal, sign
from gate_connector.local_policy import check_profile
from gate_connector.provider_catalog import binding
from gate_connector.policy import require

ORIGIN = "https://api.openai.com"
RELAY = "https://gatebykey.com"


def directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    st = path.lstat()
    require(
        path.is_dir()
        and path.resolve() == path
        and st.st_uid == os.getuid()
        and not st.st_mode & 0o077
    )
    return path


def service(*args):
    return subprocess.run(
        ["/usr/bin/systemctl", "--user", *args],
        check=True,
        timeout=30,
        stdin=subprocess.DEVNULL,
        capture_output=True,
    )


def public(key):
    return key.verify_key.encode().hex()


def secret_file():
    path = Path.home() / ".gatebykey/import/openai.key"
    directory(path.parent)
    require(path.resolve() == path)
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as f:
        import stat

        st = os.fstat(f.fileno())
        require(
            stat.S_ISREG(st.st_mode)
            and st.st_uid == os.getuid()
            and st.st_nlink == 1
            and not st.st_mode & 0o077
            and st.st_size <= 512
        )
        return f.read(513).decode("ascii").rstrip("\r\n")


def validate(value):
    require(type(value) is str and re.fullmatch("sk-[a-zA-Z0-9_-]{16,480}", value))
    require(not value.startswith(("sk-keyguard-", "sk-ant-")))


def run(data):
    os.umask(0o077)
    ident, signer = data["id"], data["signer"]
    require(UUID(ident).hex == ident and re.fullmatch("[a-f0-9]{64}", signer))
    base = directory(Path.home() / ".gatebykey")
    parent = directory(base / "nodes")
    # Serialize prepare and cleanup if an SSH connection is lost before its reply.
    fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        return manage(data, ident, signer, parent)
    finally:
        os.close(fd)


def manage(data, ident, signer, parent):
    root = parent / ident
    unit = "gatebykey-" + ident + ".service"
    unitdir = Path.home() / ".config/systemd/user"
    unitpath = unitdir / unit
    action = data["action"]
    if action == "prepare":
        require(not root.exists() and not unitpath.exists())
        require(re.fullmatch(r"/[A-Za-z0-9_./-]+", str(root)))
        require(re.fullmatch(r"/[A-Za-z0-9_./-]+", sys.executable))
        require(
            os.getuid() != 0
            and Path(
                "/var/lib/systemd/linger",
                __import__("pwd").getpwuid(os.getuid()).pw_name,
            ).is_file()
        )
        service("is-active", "default.target")
        if not data["transfer"]:
            validate(secret_file())
        with tempfile.TemporaryDirectory(dir=parent) as tmp:
            stage = Path(tmp) / ident
            stage.mkdir(mode=0o700)
            key = node.SigningKey.generate()
            node.write(stage / "node.key", key.encode())
            node.write(stage / "signer", signer.encode())
            directory(stage / "runtime")
            node.initialize(stage / "runtime/journal.db")
            proof = sign(
                key,
                "own-node-v1",
                dict(
                    id=ident,
                    signer=signer,
                    node=public(key),
                    expires=int(time.time()) + 120,
                ),
            )
            stage.rename(root)
            return proof
    if action in ("remove", "discard") and not root.exists() and not unitpath.exists():
        return {"removed": True}
    require(
        root.is_dir()
        and directory(root) == root
        and (root / "signer").read_text() == signer
    )
    key = node.private(root / "node.key")
    if action == "discard":
        # A lost prepare reply permits cleanup only of a bare node with the same signer pin.
        require(not unitpath.exists() and not unitpath.is_symlink())
        require({p.name for p in root.iterdir()} == {"signer", "node.key", "runtime"})
        require(directory(root / "runtime") == root / "runtime")
        require({p.name for p in (root / "runtime").iterdir()} == {"journal.db"})
    else:
        require(public(key) == data["node"])
    if action in ("remove", "discard"):
        if unitpath.exists():
            require(
                unitpath.resolve() == unitpath and str(root) in unitpath.read_text()
            )
            service("disable", "--now", unit)
            unitpath.unlink()
            service("daemon-reload")
        inbox = root / "runtime/receipts"
        if inbox.exists():
            inbox.rmdir()
        for f in root.glob("*.box"):
            f.unlink()
        for f in root.glob("*.policy.json"):
            f.unlink()
        for name in (
            "node.json",
            "runtime/ready",
            "runtime/journal.db",
            "runtime/journal.db-journal",
            "runtime/journal.db-wal",
            "runtime/journal.db-shm",
            "node.zip",
            "signer",
            "node.key",
        ):
            (root / name).unlink(missing_ok=True)
        (root / "runtime").rmdir()
        root.rmdir()
        return {"removed": True}
    account = str(UUID(data["account"]))
    project = str(UUID(data["project"]))
    if action == "install":
        require(not (root / "node.json").exists())
        tenant = data["tenant"]
        require(re.fullmatch("user-[0-9]+", tenant))
        config = dict(tenant=tenant, project=project, node=public(key), url=RELAY)
        profile = dict(
            operation="chat",
            origin=ORIGIN,
            provider="openai",
            models=[data["model"]],
            signer=signer,
            max_tokens=data["max_tokens"],
            max_calls=data["max_calls"],
        )
        if "usd_budget" in data or "usd_rates" in data:
            profile.update(usd_budget=data["usd_budget"], usd_rates=data["usd_rates"])
        check_profile(profile)
        if data["transfer"]:
            payload = bytes.fromhex(data["transfer"])
            values = open_credentials(key, payload)
            require(
                set(values) == {"account", "project", "credentials"}
                and values["account"] == account
                and values["project"] == project
                and set(values["credentials"]) == {"api_key"}
            )
        else:
            values = dict(
                account=account,
                project=project,
                credentials=dict(api_key=secret_file()),
            )
            payload = seal(public(key), values)
        validate(values["credentials"]["api_key"])
        payload = seal(public(key), dict(values, binding=binding(profile)))
        node.write(root / (account + ".box"), payload)
        node.write(root / (account + ".policy.json"), node.encode(profile))
        node.write(root / "node.json", node.encode(config))
        node.write(root / "node.zip", Path(__loader__.archive).read_bytes())
        selfhost.check(root, public(key))
        unitdir.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(unitdir.resolve() == unitdir)
        node.write(
            unitpath,
            f"""[Unit]
Description=GateByKey user VDS connector
After=network.target
[Service]
Type=simple
ExecStart={sys.executable} -IB {root}/node.zip serve {root}
WorkingDirectory={root}
UMask=0077
NoNewPrivileges=yes
LimitCORE=0
Restart=on-failure
RestartSec=10
[Install]
WantedBy=default.target
""".encode(),
        )
        service("daemon-reload")
        service("enable", "--now", unit)
    require(action in ("install", "check"))
    service("is-active", unit)
    value = open_credentials(key, (root / (account + ".box")).read_bytes())
    require(value["account"] == account and value["project"] == project)
    validate(value["credentials"]["api_key"])
    profile = node.base_config(root)["accounts"][account]
    require(profile["origin"] == ORIGIN and profile["signer"] == signer)
    return sign(
        key, "own-ready-v1", dict(account=account, project=project, nonce=data["nonce"])
    )


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "serve":
        try:
            selfhost.serve(Path(sys.argv[2]))
        except Exception:
            # Never let an unhandled exception put request text in the service log.
            selfhost.event("node_internal_error")
            sys.exit(1)
    else:
        try:
            print(json.dumps(run(json.load(sys.stdin))))
        except Exception:
            sys.exit(
                "VDS setup failed. Check node permissions, Python, PyNaCl and systemd user lingering."
            )
