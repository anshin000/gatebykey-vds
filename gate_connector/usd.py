"""Local per-application USD estimates. No provider prices come from the caller."""
import hashlib
import re
import time
from decimal import Decimal, ROUND_CEILING

from .diagnostics import event
from .policy import require

MILLION = 1_000_000
DAY = 86400
CAPS = ("per_request", "per_24h", "per_30d", "total")


def micros(value):
    """Parse operator-supplied USD strings exactly. No floats or implicit rounding."""
    require(type(value) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,6})(?:\.[0-9]{1,6})?", value))
    result = int(Decimal(value) * MILLION)
    require(result > 0)
    return result


def limits(profile):
    caps = profile["usd_budget"]
    require(type(caps) is dict and caps and set(caps) <= set(CAPS))
    return {name: micros(value) for name, value in caps.items()}


def validate(profile):
    limits(profile)
    if profile["operation"] == "chat":
        prices = profile.get("usd_rates")
        require(type(prices) is dict and set(prices) == set(profile["models"]))
        for pair in prices.values():
            require(type(pair) is dict and set(pair) == {"input_per_million", "output_per_million"})
            for value in pair.values():
                micros(value)
    else:
        require("usd_rates" not in profile)
        if profile["operation"].endswith(".checkout"):
            require(profile["currencies"] == ["USD"])


def consistent(profiles):
    """Every active route for a signer must agree, including uncapped routes."""
    by_signer = {}
    for profile in profiles:
        caps = limits(profile) if "usd_budget" in profile else None
        require(by_signer.setdefault(profile["signer"], caps) == caps)


def chat_cost(prices, inputs, outputs):
    amount = inputs * micros(prices["input_per_million"]) + outputs * micros(prices["output_per_million"])
    return (amount + MILLION - 1) // MILLION


def estimate(job, profile, fields, order, approved):
    if job["operation"] == "chat":
        # Text only. Allow for framing plus a 2x margin on the serialized input.
        require(all(type(msg["content"]) is str for msg in fields["messages"]))
        return chat_cost(profile["usd_rates"][fields["model"]],
                         2 * (len(job["body"].encode("utf-8")) + 1024), fields["max_tokens"])
    if job["operation"] == "media":
        if fields["action"] != "generate":
            return 0
        value = approved["quote"]["usd"]
        require(type(value) in (float, int) and 0 < value < 10**7)
        return int((Decimal(str(value)) * MILLION).to_integral_value(rounding=ROUND_CEILING))
    require(job["operation"].endswith(".checkout") and order["currency"] == "USD")
    return order["amount_minor"] * 10000


def owner_id(profile):
    return hashlib.sha256(bytes.fromhex(profile["signer"])).hexdigest()


def usage(db, profile, accounts, now):
    exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='usd_spend'").fetchone()
    # Do not silently interpret unpriced history (including legacy attempts) as zero.
    for account, grant in accounts.items():
        if grant["signer"] != profile["signer"]:
            continue
        query = "SELECT 1 FROM attempts a WHERE a.account=?"
        if exists:
            query += " AND NOT EXISTS (SELECT 1 FROM usd_spend s WHERE s.id=a.id)"
        if db.execute(query + " LIMIT 1", (account,)).fetchone():
            return None
    if not exists:
        return dict.fromkeys(CAPS, 0)
    day, month, total, latest = db.execute("""
        WITH spend AS (
            SELECT stamp, CASE WHEN a.status='completed' THEN coalesce(metered,held)
                               ELSE max(held,coalesce(metered,0)) END AS cost
            FROM usd_spend s LEFT JOIN attempts a ON a.id=s.id WHERE owner=?
        )
        SELECT coalesce(sum(cost) FILTER (WHERE stamp>?),0),
               coalesce(sum(cost) FILTER (WHERE stamp>?),0),
               coalesce(sum(cost),0),coalesce(max(stamp),0) FROM spend
    """, (owner_id(profile), now - DAY, now - 30 * DAY)).fetchone()
    if latest > now:
        return None
    return dict(per_request=0, per_24h=day, per_30d=month, total=total)


def report(db, profile, accounts):
    caps = limits(profile)
    spent = usage(db, profile, accounts, int(time.time()))
    require(spent is not None)
    def dollars(value):
        return f"{value // MILLION}.{value % MILLION:06d}"
    return {name: dict(limit=dollars(cap), remaining=dollars(max(0, cap - spent[name])))
            for name, cap in caps.items()}


def reserve(db, ref, profile, accounts, amount):
    """Run inside the same BEGIN IMMEDIATE as the caller's attempt reservation."""
    require(db.in_transaction)
    now = int(time.time())
    spent = usage(db, profile, accounts, now)
    if spent is None:
        return "usd_history"
    caps = limits(profile)
    for name in CAPS:
        if name in caps and amount and spent[name] + amount > caps[name]:
            return "usd_" + name
    db.execute("""CREATE TABLE IF NOT EXISTS usd_spend (
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, stamp INTEGER NOT NULL,
        held INTEGER NOT NULL CHECK(held>=0), metered INTEGER CHECK(metered>=0))""")
    db.execute("CREATE INDEX IF NOT EXISTS usd_by_owner ON usd_spend(owner,stamp)")
    db.execute("INSERT INTO usd_spend VALUES (?,?,?,?,NULL)", (ref, owner_id(profile), now, amount))


def meter(db, job, profile, fields, result, held, approved):
    # A lower amount only takes effect when the signed reply is durably completed.
    if job["operation"] == "chat":
        usage = result["usage"]
        values = (usage["prompt_tokens"], usage["completion_tokens"])
        require(all(type(n) is int and 0 <= n < 10**9 for n in values))
        require(values[0] > 0)
        cost = chat_cost(profile["usd_rates"][fields["model"]], *values)
    elif job["operation"] == "media" and fields["action"] == "generate":
        credits = approved["quote"]["credits"]
        cost = max(held, (held * result["credits_charged"] + credits - 1) // credits)
    else:
        return
    with db:
        require(db.execute("UPDATE usd_spend SET metered=? WHERE id=? AND metered IS NULL",
                           (cost, job["id"])).rowcount == 1)
    if cost > held:
        event("usd_estimate_exceeded")
