"""Outbound HTTPS execution. No arbitrary URL, headers, redirects, proxy or retries."""

import hashlib
import http.client
import ipaddress
import json
import os
import socket
import sqlite3
import ssl
import time
from contextlib import closing
from pathlib import Path
from .transport import PLANS, authorize, filtered

from . import ledger, usd
from .diagnostics import event, rejected
from .provider_catalog import resolve, DEFAULTS
from .policy import ID, decode, origin, project_response, require, validate


def _approved_connect(address, timeout, source_address):
    """Use the firewall's answer for this exact host, keeping TLS and Host unchanged."""
    host, port = address
    require(port == 443)
    routes = json.loads(Path("/run/gatebykey-routes.json").read_bytes())
    if host not in routes:
        # Manual pins are still enforced by nftables.
        return socket.create_connection(address, timeout, source_address)
    values = routes[host]
    require(type(values) is list and 1 <= len(values) <= 128)
    for value in values:
        require(type(value) is str and "%" not in value)
        addr = ipaddress.ip_address(value)
        require(addr.is_global and not addr.is_multicast and not addr.is_reserved
                and not getattr(addr, "ipv4_mapped", None))
    deadline = time.monotonic() + timeout
    for value in values:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            return socket.create_connection((value, port), remaining, source_address)
        except OSError:
            # Only TCP setup can fail over. No TLS handshake or HTTP request yet.
            continue
    raise OSError("No reachable approved address")


def https_connection(*args, **kwargs):
    conn = http.client.HTTPSConnection(*args, **kwargs)
    if os.environ.get("GATEBYKEY_NETWORK_PLAN") == "1":
        conn._create_connection = _approved_connect
    return conn


def initialize(path):
    # Explicit initialization keeps a lost state volume from silently resetting quotas.
    path = Path(path)
    path.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(path)) as db:
        db.execute("""CREATE TABLE attempts (
            id TEXT PRIMARY KEY, digest TEXT NOT NULL, account TEXT NOT NULL, status TEXT NOT NULL
        )""")


def _reserve(db, job, limit, order, budgets=None, *, spend=None, media_read=None):
    # Independent VDS delivery journal. Gate's application-level idempotency is upstream.
    stable = {k: v for k, v in job.items() if k != "expires_at"}
    digest = hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT digest, status FROM attempts WHERE id=?", (job["id"],)).fetchone()
        if row:
            status = "conflict" if row[0] != digest else "duplicate_" + row[1]
            rejected(status)
            return status
        used = db.execute("SELECT COUNT(*) FROM attempts WHERE account=?", (job["account"],)).fetchone()[0]
        if used >= limit:
            rejected("quota_exhausted")
            return "quota_exhausted"
        if media_read is not None:
            from .media import has_object
            if not has_object(db, job["account"], media_read):
                rejected("media_access")
                return "denied"
        if budgets is not None:
            ledger.tables(db)
            rows = db.execute("""SELECT o.amount_minor, o.currency FROM attempts a
                               LEFT JOIN operations o ON a.id=o.id WHERE a.account=?""", (job["account"],))
            reserved = 0
            for amount, currency in rows:
                if amount is None or currency is None:
                    rejected("budget_missing_history")
                    return "quota_exhausted"
                if currency == order["currency"]:
                    reserved += amount
            if reserved + order["amount_minor"] > budgets[order["currency"]]:
                rejected("budget_exhausted")
                return "quota_exhausted"
        if spend is not None:
            reason = usd.reserve(db, job["id"], *spend)
            if reason:
                rejected(reason)
                return "quota_exhausted"
        # Remains uncertain if we crash at any point before recording the outcome.
        db.execute("INSERT INTO attempts VALUES (?, ?, ?, 'unknown')", (job["id"], digest, job["account"]))
        ledger.record(db, job, order)
    return None


def _connection(target,ca_file):
    return https_connection(target.hostname,target.port,context=ssl.create_default_context(cafile=ca_file),timeout=10)


def _exchange(target,ca_file,path,headers,body,deadline,method="POST",offset=None):
    with closing(_connection(target,ca_file)) as conn:
        conn.connect()
        peer=ipaddress.ip_address(conn.sock.getpeername()[0])
        require(peer.is_global and not peer.is_multicast and not peer.is_reserved
                and not getattr(peer,"ipv4_mapped",None))
        require(time.time()<deadline)
        conn.request(method,path,body,headers)
        with conn.getresponse() as response:
            if offset is not None:
                from .media import read_chunk
                return read_chunk(response,offset,[headers["Authorization"].removeprefix("Bearer ")])
            if not 200 <= response.status < 300:
                event("provider_http_error")
                raise ValueError("Provider HTTP error")
            raw=response.read(262145)
            require(len(raw)<=262144)
    return decode(raw.decode("utf8"))


def _send(job,profile,fields,credentials,ca_file):
    target=origin(profile["origin"])
    record=resolve(profile)
    plan=PLANS[DEFAULTS[job["operation"]]]
    plan=plan.get("legacy",plan)
    vision = job["operation"] == "chat" and type(fields["messages"][-1]["content"]) is list
    if vision:
        from .vision import openai_vision_input
        fields = openai_vision_input(fields)
    path,headers,raw,blocked=authorize(plan,credentials,job["id"],fields,record["path"])
    if job["operation"] == "chat" and not vision:
        raw = job["body"].encode("utf8")
    reply=_exchange(target,ca_file,path,headers,raw,job["expires_at"])
    result=project_response(job["operation"],reply,profile)
    return filtered(result,blocked)


def execute(raw, config, state_path, *, credential_reader, defer_completion=False, sealed_chat=False):
    """Return only protocol status and allowlisted results. Never serialize an exception."""
    reply = {"status": "denied"}
    try:
        job = decode(raw)
        if isinstance(job.get("id"), str) and ID.fullmatch(job["id"]):
            reply["id"] = job["id"]
        profile, fields = validate(job, config)
        if job["operation"] == "chat" and any(type(msg["content"]) is list for msg in fields["messages"]):
            require(sealed_chat)
        order = config.get("orders", {}).get(job["id"], {})
        approved = None
        if job["operation"] == "media" and fields["action"] == "generate":
            from .media import approved_generation
            try:
                approved = approved_generation(profile["policy"], fields, job["account"], config["node"], job["id"])
            except Exception:
                rejected("media_approval")
                return reply
        spend = None
        if "usd_budget" in profile:
            amount = usd.estimate(job, profile, fields, order, approved)
            spend = (profile, config["accounts"], amount)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, ArithmeticError):
        rejected("policy_denied")
        return reply
    reason = "credential_unavailable"
    try:
        reply["status"] = "unavailable"
        credentials = credential_reader(job["account"])
        reason = "journal_unavailable"
        with closing(sqlite3.connect(Path(state_path).resolve().as_uri() + "?mode=rw", uri=True)) as db:
            media_read = fields if job["operation"] == "media" and fields["action"] in ("status", "asset") else None
            status = _reserve(db, job, profile["max_calls"], order, profile.get("max_total_minor"),
                              spend=spend, media_read=media_read)
            if status:
                return {**reply, "status": status}
            reply["status"] = "unknown"
            reason = "provider_result_unknown"
            if job["operation"]=="media":
                from .media import MediaDenied, run
                def call(host,path,headers,raw,deadline,**options):
                    require("https://"+host==profile["origin"])
                    return _exchange(origin(profile["origin"]),config.get("provider_ca"),path,headers,raw,deadline,**options)
                try:
                    result=run(PLANS[profile["provider"]],credentials,profile["policy"],fields,job["account"],
                               config["node"],job["id"],job["expires_at"],db,call)
                except MediaDenied as exc:
                    rejected(exc.args[0])
                    return reply
            else:
                result = _send(job, profile, fields, credentials, config.get("provider_ca"))
            reason = "journal_commit_unknown"
            if spend is not None:
                usd.meter(db, job, profile, fields, result, amount, approved)
            if not defer_completion:
                with db:
                    db.execute("UPDATE attempts SET status='completed' WHERE id=?", (job["id"],))
            return {**reply, "status": "completed", "result": result}
    except Exception:
        if reply["status"] == "unavailable":
            rejected(reason)
        else:
            event(reason)
        # Even transport errors can include a credential-bearing URL.
        return reply
