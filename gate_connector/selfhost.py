"""GateByKey customer VDS. No application signing or submission commands."""
import argparse
import tempfile
import os
import json
import random
import sqlite3
import stat
import sys
import time
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4

from nacl.signing import VerifyKey

from . import node, ledger, usd
from .diagnostics import event, rejected
from .local_policy import check_profile
from .provider_catalog import CATALOG, LIMIT, binding, check_box, signed_catalog
from .policy import decode, require
from .secure import encode, open_credentials, seal, sign


def check(home, public, *, archive=False, reconciled=False):
    """Local readiness only. Never open a provider credential or contact a peer."""
    runtime = home / "runtime"
    journal = runtime / "journal.db"
    for path in (home / "node.key", home / "node.json", runtime, journal,
                 *home.glob("*.policy.json"), *home.glob("*.box")):
        if not path.exists():
            event("state_file_missing")
            raise ValueError("Incomplete installation")
        info = path.lstat()
        require(stat.S_ISDIR(info.st_mode) if path == runtime else stat.S_ISREG(info.st_mode))
        if os.name == "posix":
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                event("state_file_permissions")
                raise ValueError("Check owner and mode")
    config = node.base_config(home)
    require(config["node"] == public)
    if {p.stem for p in home.glob("*.box")} != set(config["accounts"]):
        event("grant_file_mismatch")
        raise ValueError("Unpaired grant")
    if not archive and not config["accounts"]:
        event("no_active_grants")
        raise ValueError("Authorize a local grant first")
    with closing(sqlite3.connect(journal.as_uri() + "?mode=ro", uri=True)) as db:
        require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)])
        ledger.compatible(db)
        if reconciled:
            ledger.require_reconciled(db)
    print("Local configuration and journal present. No network calls made.")


def trust(home, key, args):
    account = str(args.account)
    config = node.base_config(home)
    public = key.verify_key.encode().hex()
    require(public == config["node"])
    signer = VerifyKey(bytes.fromhex(args.signer))
    require(signer.encode() != key.verify_key.encode())
    profile = decode(args.policy.read_text(encoding="utf-8"))
    require("signer" not in profile and profile["origin"] == args.allow_origin)
    profile["signer"] = signer.encode().hex()
    require("provider_record" not in profile)
    options = [getattr(args, name, None) for name in ("catalog", "catalog_signature", "catalog_key", "catalog_sha256")]
    if any(options):
        require(all(options))
        require(args.catalog_key not in (public, profile["signer"]))
        require(profile["operation"] == "chat" and profile["provider"] not in CATALOG)
        with args.catalog.open("rb") as stream, args.catalog_signature.open("rb") as signature:
            catalog = signed_catalog(stream.read(LIMIT + 1), args.catalog_sha256,
                                     args.catalog_key, signature.read(65))
        profile["provider_record"] = dict(catalog[profile["provider"]])
    check_profile(profile)
    usd.consistent([*config["accounts"].values(), profile])
    if profile["operation"].endswith(".checkout"):
        from urllib.parse import urlsplit
        if len({urlsplit(profile[n]).hostname for n in ("success_url", "cancel_url", "callback_url")
                if profile[n]}) > 1:
            event("verify_separate_payment_hosts")
    box = home / (account + ".box")
    policy = home / (account + ".policy.json")
    require(not box.exists() and not policy.exists())
    from .provider_catalog import DEFAULTS
    from .transport import key_names, PLANS
    expected=key_names(PLANS[DEFAULTS[profile["operation"]]])
    if args.sealed:
        data = args.sealed.read_bytes()
        contents = open_credentials(key, data)
        require(contents["project"] == config["project"] and contents["account"] == account)
        if "binding" in contents or "profile" in contents:
            check_box(profile, contents)
        secrets = contents["credentials"]
    else:
        secrets = {"api_key": node.hidden("Provider API key")}
        if "api_secret" in expected:
            secrets["api_secret"] = node.hidden("Provider signing secret")
    require(type(secrets) is dict and set(secrets) == expected)
    data = seal(public, dict(project=config["project"], account=account, credentials=secrets,
                             binding=binding(profile)))
    # Publish only complete files, never overwrite a concurrent grant. Policy is last.
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        staged = Path(tmp)
        node.write(staged / "box", data)
        node.write(staged / "policy", encode(profile))
        os.link(staged / "box", box)
        try:
            os.link(staged / "policy", policy)
        except BaseException:
            if box.exists() and not box.is_symlink() and box.samefile(staged / "box"):
                box.unlink()
            raise


def import_receipt(home, path):
    require(stat.S_ISREG(path.lstat().st_mode))
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 8192)
        raw = stream.read(8193)
        require(len(raw) <= 8192)
    receipt = decode(raw.decode("utf-8"))
    cfg = node.base_config(home)
    account = str(UUID(receipt["data"]["account"]))
    # Reconciliation is opt-in. A payment application key alone never suffices.
    pin = Path("/etc/gatebykey/reconciliation.pub")
    require(pin.is_file())
    info = pin.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
    signer = VerifyKey(bytes.fromhex(pin.read_text().strip())).encode().hex()
    require(account in cfg["accounts"] and signer != cfg["node"])
    require(all(signer != profile["signer"] for profile in cfg["accounts"].values()))
    ledger.automatic(Path(cfg["state"]), cfg["project"], account, signer, receipt)


def process_inbox(home):
    inbox = home / "runtime" / "receipts"
    require(not inbox.parent.is_symlink())
    inbox.mkdir(exist_ok=True, mode=0o700)
    require(stat.S_ISDIR(inbox.lstat().st_mode))
    for index, path in enumerate(inbox.glob("*.json")):
        if index >= 20:
            break
        try:
            # Claim one file before opening it. A crash leaves a retryable .json file.
            path = path.rename(inbox / ("receipt-" + uuid4().hex + ".json"))
            import_receipt(home, path)
        except (sqlite3.Error, OSError):
            event("reconciliation_storage_error")
            return
        except Exception:
            path.replace(path.with_suffix(".rejected"))
            event("reconciliation_rejected")
        else:
            path.unlink()
            event("reconciliation_recorded")


def serve(home, poll=None, sleep=time.sleep):
    marker = home / "runtime/ready"
    marker.unlink(missing_ok=True)
    try:
        _loop(home, poll, sleep, marker)
    finally:
        marker.unlink(missing_ok=True)


def _loop(home, poll, sleep, marker):
    # Retry only polling. A provider request is never replayed here.
    delay = 3
    failed = False
    while True:
        process_inbox(home)
        try:
            started = time.monotonic()
            busy = poll(home) if poll else node.tick(home, wait=10)
        except (node.RelayFailure, TimeoutError) as exc:
            marker.unlink(missing_ok=True)
            code = str(exc) if isinstance(exc, node.RelayFailure) else "relay_timeout"
            wait = random.randint(delay, min(60, delay + 3))
            event(code, retry_seconds=wait)
            sleep(wait)
            delay, failed = min(60, delay * 2), True
            continue
        if not marker.is_file():
            node.write(marker, b"ok")
        else:
            marker.touch()
        if failed:
            event("relay_recovered")
        delay, failed = 3, False
        # An older relay or a full waiting pool returns immediately. Keep the
        # previous idle backoff in that case, without adding it after a long wait.
        if not busy and time.monotonic() - started < 3:
            sleep(3)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path("/var/lib/gatebykey"))
    actions = parser.add_subparsers(dest="action", required=True)
    checks = actions.add_parser("check")
    checks.add_argument("--archive", action="store_true")
    checks.add_argument("--reconciled", action="store_true")
    for action in ("node-key", "show", "run", "once", "exchange"):
        actions.add_parser(action)
    join = actions.add_parser("join")
    join.add_argument("tenant")
    join.add_argument("project", type=UUID)
    join.add_argument("--url", choices=["https://gatebykey.com"], default="https://gatebykey.com")
    add = actions.add_parser("trust")
    add.add_argument("account", type=UUID)
    add.add_argument("signer", help="Application public key, verified independently")
    add.add_argument("policy", type=Path)
    add.add_argument("--allow-origin", required=True, help="HTTPS provider origin verified separately")
    add.add_argument("--catalog", type=Path, help="Reviewed offline catalog for a new chat provider")
    add.add_argument("--catalog-signature", type=Path, help="Detached raw Ed25519 signature")
    add.add_argument("--catalog-key", help="Independently verified release public key in hex")
    add.add_argument("--catalog-sha256", help="Operator-approved SHA-256 of exact catalog bytes")
    add.add_argument("sealed", type=Path, nargs="?", help="Optional sealed credential file")
    actions.add_parser("revoke").add_argument("account", type=UUID)
    actions.add_parser("budget", help="Show local USD caps and remaining allowance").add_argument("account", type=UUID)
    pending = actions.add_parser("pending", help="List ambiguous results, including legacy records")
    pending.add_argument("--history", action="store_true")
    reconcile = actions.add_parser("reconcile", help="Record a decision after independent provider verification")
    reconcile.add_argument("account", type=UUID)
    reconcile.add_argument("job_id")
    reconcile.add_argument("outcome", choices=("confirmed", "not-created"))
    reconcile.add_argument("--evidence", type=Path, required=True)
    reconcile.add_argument("--verified", action="store_true", required=True)
    actions.add_parser("apply-receipt").add_argument("receipt", type=Path)
    args = parser.parse_args()
    home = args.home.resolve()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        require(not home.stat().st_mode & 0o077 and home.stat().st_uid == os.getuid())
    if args.action == "node-key":
        require(not any(home.iterdir()))
        node.identity(home, "node.key")
        (home / "runtime").mkdir(mode=0o700)
        node.initialize(home / "runtime" / "journal.db")
        return
    key = node.private(home / "node.key")
    public = key.verify_key.encode().hex()
    if args.action == "check":
        check(home, public, archive=args.archive, reconciled=args.reconciled)
    elif args.action=="exchange":
        try:
            raw=sys.stdin.buffer.read(98305)
            require(0<len(raw)<=98304)
            packet=decode(raw.decode("utf8"))
            require(packet["job"]["operation"]=="media")
        except (ValueError, KeyError, TypeError, RecursionError):
            rejected("malformed_packet")
            raise
        reply=node.deliver(packet,node.base_config(home),key)
        sys.stdout.buffer.write(encode(reply)+b"\n")
    elif args.action == "show":
        print("Public Ed25519:", public)
    elif args.action == "join":
        require(not (home / "node.json").exists())
        config = dict(tenant=args.tenant, project=str(args.project), url=args.url, node=public)
        code = node.hidden("One-time pairing code")
        node.call(args.url, "join", sign(key, "join", {**config, "code": code}))
        node.write(home / "node.json", encode(config))
        print("Check this public key in the portal before confirming:", public)
    elif args.action == "trust":
        trust(home, key, args)
    elif args.action == "revoke":
        paths = [home / (str(args.account) + suffix) for suffix in (".policy.json", ".box")]
        if not all(path.exists() for path in paths):
            event("grant_already_absent_or_incomplete")
        for path in paths:
            path.unlink(missing_ok=True)
        require(not any(path.exists() for path in paths))
        print("Local grant removed. Record the new grant digest and rotate provider credentials.")
    elif args.action == "budget":
        config = node.base_config(home)
        require(config["node"] == public)
        accounts = config["accounts"]
        profile = accounts[str(args.account)]
        with closing(sqlite3.connect(Path(config["state"]).as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            print(json.dumps(usd.report(db, profile, accounts) if "usd_budget" in profile else None))
    elif args.action == "pending":
        print(json.dumps(ledger.report(home / "runtime/journal.db", args.history)))
    elif args.action == "reconcile":
        require(args.evidence.is_file() and args.evidence.stat().st_size <= 1024 * 1024)
        ledger.reconcile(home / "runtime/journal.db", str(args.account), args.job_id, args.outcome,
                         args.evidence.read_bytes())
        print("Decision recorded. The attempt and quota are preserved.")
    elif args.action == "apply-receipt":
        import_receipt(home, args.receipt)
    elif args.action == "once":
        node.tick(home)
    elif args.action == "run":
        serve(home)


if __name__ == "__main__":
    try:
        main()
    except node.RelayFailure as exc:
        event(str(exc))
        sys.exit(75)
    except sqlite3.Error:
        event("journal_check_failed")
        sys.exit(74)
    except (ValueError, KeyError, TypeError, FileNotFoundError, PermissionError):
        event("local_configuration_or_authorization_error")
        sys.exit(78)
    except Exception:
        event("node_internal_error")
        sys.exit(1)
