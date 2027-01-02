import getpass
import hashlib
import socket
import ssl
from urllib.error import URLError, HTTPError
from http.client import HTTPException
from .diagnostics import event, rejected
import warnings
import os
import sqlite3
from contextlib import closing, ExitStack
import sys
import time
from pathlib import Path
from uuid import UUID
from urllib.request import build_opener, HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request

from nacl.signing import SigningKey

from .executor import initialize as initialize, https_connection
from .policy import decode, require
from .secure import encode, seal, sign, execute_signed, digest
from .local_policy import check_profile
from . import usd


class RelayHTTPS(HTTPSHandler):
    def https_open(self, req):
        return self.do_open(https_connection, req)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class RelayFailure(Exception):
    """Only these transport failures qualify for automatic polling backoff."""


def call(base, action, packet):
    require(base == "https://gatebykey.com")
    require(action in ("join", "pull", "complete"))
    headers = {"Content-Type": "application/json"}
    req = Request(base + "/relay/" + action + "/", data=encode(packet), headers=headers)
    try:
        with build_opener(ProxyHandler({}), NoRedirect(), RelayHTTPS()).open(req, timeout=15) as result:
            raw = result.read(98305)
    except HTTPError as exc:
        if exc.code in (408, 425, 429) or 500 <= exc.code < 600:
            raise RelayFailure("relay_busy") from None
        event("relay_refused", http_status=exc.code)
        raise ValueError("Check enrollment and grant") from None
    except (OSError, HTTPException) as exc:
        err = exc.reason if isinstance(exc, URLError) else exc
        if isinstance(err, ssl.SSLCertVerificationError):
            event("relay_certificate_invalid")
            raise ValueError("Untrusted relay certificate") from None
        reason = "relay_dns" if isinstance(err, socket.gaierror) else "relay_connection"
        raise RelayFailure(reason) from None
    try:
        require(len(raw) <= 98304)
        return decode(raw.decode())
    except (ValueError, RecursionError):
        if action == "pull":
            rejected("malformed_packet")
        raise


def write(path, data):
    with path.open("xb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())


def hidden(prompt):
    if not sys.stdin.isatty():
        raise ValueError("A private terminal is required")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        value = getpass.getpass(prompt + ": ")
    require(value and value.isprintable())
    return value


def private(path):
    if os.name == "posix":
        require(not path.stat().st_mode & 0o077 and path.stat().st_uid == os.getuid())
    return SigningKey(path.read_bytes())


def identity(home, name):
    key = SigningKey.generate()
    write(home / name, key.encode())
    print("Public Ed25519:", key.verify_key.encode().hex())


def base_config(home):
    config = decode((home / "node.json").read_text())
    require(set(config) == {"tenant", "project", "node", "url"})
    require(config["url"] == "https://gatebykey.com")
    config.update(state=str(home / "runtime" / "journal.db"), secret_dir=str(home), accounts={})
    for path in home.glob("*.policy.json"):
        account = str(UUID(path.name.split(".")[0]))
        require(path.name == account + ".policy.json")
        profile = decode(path.read_text(encoding="utf-8"))
        check_profile(profile)
        config["accounts"][account] = profile
    usd.consistent(config["accounts"].values())
    return config


def current_grant(config, account):
    # A long poll may span revocation. Check disk before even looking up a reply.
    try:
        profile = config["accounts"][account]
        require(str(UUID(account)) == account)
        root = Path(config["secret_dir"])
        policy, box = root / (account + ".policy.json"), root / (account + ".box")
        require(not policy.is_symlink() and not box.is_symlink() and box.is_file() and policy.is_file())
        require(encode(decode(policy.read_text(encoding="utf-8"))) == encode(profile))
        return hashlib.sha256(box.read_bytes()).hexdigest()
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def deliver(packet, config, key):
    """Replay the same signed reply after a lost ACK. Never replay a provider call."""
    from .secure import open_credentials
    try:
        require(type(packet) is dict and type(packet.get("job")) is dict)
        account = packet["job"].get("account")
        require(type(account) is str)
        grant = current_grant(config, account)
        if grant:
            fingerprint = digest(dict(packet=packet, profile=config["accounts"][account], box=grant))
    except (ValueError, TypeError, RecursionError):
        rejected("malformed_packet")
        raise
    if not grant:
        return execute_signed(packet, dict(config, accounts={}), key)
    with ExitStack() as stack:
        try:
            uri = Path(config["state"]).resolve().as_uri() + "?mode=rw"
            db = stack.enter_context(closing(sqlite3.connect(uri, uri=True)))
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS replies (fingerprint TEXT PRIMARY KEY, expires INTEGER, sealed BLOB)")
                db.execute("DELETE FROM replies WHERE expires<=?", (int(time.time()),))
                found = db.execute("SELECT sealed FROM replies WHERE fingerprint=?", (fingerprint,)).fetchone()
            if found:
                return open_credentials(key, found[0])
        except Exception:
            rejected("journal_unavailable")
            raise
        reply = execute_signed(packet, config, key, defer_completion=True)
        if reply["data"]["result"]["status"] == "completed":
            # A crash during sealing or caching leaves an unknown, never a false completion.
            sealed = seal(config["node"], reply)
            with db:
                changed = db.execute("UPDATE attempts SET status='completed' "
                                     "WHERE id=? AND account=? AND status='unknown'",
                                     (packet["job"]["id"], account))
                require(changed.rowcount == 1)
                db.execute("INSERT INTO replies VALUES (?,?,?)",
                           (fingerprint, packet["job"]["expires_at"], sealed))
        return reply


def tick(home, transport=call, *, wait=0):
    require(type(wait) is int and 0 <= wait <= 10)
    config = base_config(home)
    key = private(home / "node.key")
    require(config["node"] == key.verify_key.encode().hex())
    path = Path(config["state"])
    require(path.is_file() and config["accounts"])
    require({p.stem for p in home.glob("*.box")} == set(config["accounts"]))
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("SELECT id, digest, account, status FROM attempts LIMIT 0")
    def post(action, **payload):
        msg = {"project": config["project"], "counter": time.time_ns(), **payload}
        return transport(config["url"], action, sign(key, action, msg))
    response = post("pull", **({"wait": wait} if wait else {}))
    if (type(response) is not dict or response.get("profile") is not None
            or (response.get("packet") is not None and "ref" not in response)):
        rejected("malformed_packet")
        raise ValueError("Unexpected relay response")
    if response.get("packet") is not None:
        reply = deliver(response["packet"], config, key)
        post("complete", ref=response["ref"], reply=reply)
    return bool(response.get("packet"))
