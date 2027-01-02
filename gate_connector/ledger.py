"""Local reconciliation. No network retries or settlement decisions here."""
import hashlib
import sqlite3
import time
from contextlib import closing

from .policy import ID, require


def compatible(db):
    """Version zero covers the original attempts journal and its additive extensions."""
    require(db.execute("PRAGMA user_version").fetchone() == (0,))
    expected = {
        "attempts": "id digest account status",
        "replies": "fingerprint expires sealed",
        "operations": "id created operation amount_minor currency",
        "resolutions": "id checked outcome evidence",
        "usd_spend": "id owner stamp held metered",
    }
    for table, names in expected.items():
        fields = db.execute("PRAGMA table_info(" + table + ")").fetchall()
        if table != "attempts" and not fields:
            continue
        require([column[1] for column in fields] == names.split())
        require([column[5] for column in fields] == [1] + [0] * (len(fields) - 1))
    require(not db.execute("SELECT 1 FROM attempts WHERE status NOT IN ('completed','unknown') LIMIT 1").fetchone())


def require_reconciled(db):
    """Read-only restore gate, including legacy attempts with no operation record."""
    tables_present = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    query = "SELECT 1 FROM attempts a WHERE a.status='unknown'"
    if "operations" in tables_present:
        query += " AND NOT EXISTS (SELECT 1 FROM operations o WHERE o.id=a.id AND o.operation='chat')"
    if "resolutions" in tables_present:
        query += """ AND NOT EXISTS (SELECT 1 FROM resolutions r WHERE r.id=a.id
                     AND r.outcome IN ('confirmed','not-created'))"""
    if db.execute(query + " LIMIT 1").fetchone():
        raise ValueError("Reconcile pending payments and legacy attempts before restoring service")


def tables(db):
    # Additive schema. Older nodes still understand the original attempts table.
    db.execute("""CREATE TABLE IF NOT EXISTS operations (
        id TEXT PRIMARY KEY, created INTEGER NOT NULL, operation TEXT NOT NULL,
        amount_minor INTEGER, currency TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS resolutions (
        id TEXT PRIMARY KEY, checked INTEGER NOT NULL, outcome TEXT NOT NULL,
        evidence TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS attempts_by_account ON attempts(account)")


def record(db, job, order):
    tables(db)
    db.execute("INSERT INTO operations VALUES (?,?,?,?,?)",
               (job["id"], int(time.time()), job["operation"],
                order.get("amount_minor"), order.get("currency")))


def report(path, history=False):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True)) as db:
        with db:
            tables(db)
        query = """SELECT a.id, a.account, a.status, o.created, o.operation, o.amount_minor,
                   o.currency, r.outcome, r.checked FROM attempts a
                   LEFT JOIN operations o ON a.id=o.id LEFT JOIN resolutions r ON a.id=r.id
                   WHERE a.status='unknown'"""
        if not history:
            query += " AND r.id IS NULL"
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(query + " ORDER BY o.created, a.id")]


def reconcile(path, account, job_id, outcome, evidence):
    """Record an operator-verified decision. Never remove the reservation."""
    require(ID.fullmatch(job_id) and outcome in ("confirmed", "not-created"))
    require(0 < len(evidence) <= 1024 * 1024)
    fingerprint = hashlib.sha256(evidence).hexdigest()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        tables(db)
        row = db.execute("SELECT status FROM attempts WHERE id=? AND account=?", (job_id, account)).fetchone()
        require(row == ("unknown",))
        prior = db.execute("SELECT outcome,evidence FROM resolutions WHERE id=?", (job_id,)).fetchone()
        if prior:
            require(prior == (outcome, fingerprint))
            return
        db.execute("INSERT INTO resolutions VALUES (?,?,?,?)", (job_id, int(time.time()), outcome, fingerprint))


def automatic(path, project, account, key, receipt):
    """Consume only a signed decision from the separately trusted application."""
    from .secure import verify, encode
    data = verify(key, "reconciliation", receipt)
    require(set(data) == {"project", "account", "id", "operation", "amount_minor", "currency",
                          "outcome", "evidence_sha256"})
    require(data["project"] == project and data["account"] == account)
    require(type(data["amount_minor"]) is int and data["operation"] in ("stripe.checkout", "betatransfer.checkout"))
    require(len(data["evidence_sha256"]) == 64 and len(bytes.fromhex(data["evidence_sha256"])) == 32)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT operation,amount_minor,currency FROM operations WHERE id=?", (data["id"],)).fetchone()
        require(row == (data["operation"], data["amount_minor"], data["currency"]))
    reconcile(path, account, data["id"], data["outcome"], encode(receipt))
