"""Local controls for the generation-v1 protocol. Network I/O is supplied by the executor."""

import base64
import hashlib
import math
import re
import time
from gate_connector import secure
from gate_connector.policy import require
from .transport import authorize, filtered

MODEL = r"[A-Za-z0-9][A-Za-z0-9_./:-]{0,159}"
CHUNK = 20480


def check_policy(policy, signer):
    require(
        type(policy) is dict and set(policy) == {"models", "limit", "daily", "approver"}
    )
    models = policy["models"]
    require(
        type(models) is dict
        and 1 <= len(models) <= 2
        and set(models) <= {"image", "video"}
    )
    for model in models.values():
        require(
            type(model) is str
            and re.fullmatch(MODEL, model)
            and model.lower() != "auto"
        )
    require(type(policy["limit"]) is int and type(policy["daily"]) is int)
    require(0 <= policy["limit"] <= policy["daily"] <= 1000000)
    if policy["limit"]:
        require(
            re.fullmatch("[a-f0-9]{64}", policy["approver"])
            and policy["approver"] != signer
        )
    else:
        require(policy["approver"] == "" and policy["daily"] == 0)


def spec(body, policy):
    kind = body["type"]
    require(kind in policy["models"] and body["model"] == policy["models"][kind])
    q = dict(type=kind, model=body["model"], quantity=1)
    if kind == "video":
        seconds = body["duration_seconds"]
        require(type(seconds) is int and 3 <= seconds <= 45)
        q["duration_seconds"] = seconds
    return q


def validate(body, policy, plan):
    require(type(body) is dict)
    action = body["action"]
    if action == "models":
        require(set(body) == {"action"})
    elif action == "status":
        require(
            set(body) == {"action", "job_id"}
            and re.fullmatch(plan["job_pattern"], body["job_id"])
        )
    elif action == "asset":
        require(
            set(body) == {"action", "asset_id", "offset"}
            and type(body["asset_id"]) is int
            and 0 < body["asset_id"] < 2**63
            and type(body["offset"]) is int
            and 0 <= body["offset"] < 2**31
            and body["offset"] % CHUNK == 0
        )
    else:
        q = spec(body, policy)
        fields = {"action", "type", "model"} | (
            {"duration_seconds"} if q["type"] == "video" else set()
        )
        if action == "estimate":
            require(set(body) == fields)
        else:
            require(action == "generate" and policy["limit"] > 0)
            require(set(body) == fields | {"prompt", "approval"})
            prompt = body["prompt"]
            require(
                type(prompt) is str
                and 0 < len(prompt) <= 4000
                and prompt.isprintable()
                and prompt == prompt.strip()
            )
    return action


def approval(account, node, ref, request, quote, expires):
    return dict(
        account=account,
        node=node,
        ref=ref,
        request=secure.digest(request),
        quote=quote,
        expires=expires,
    )


def quote(payload, q, plan):
    result = {name: payload[field] for name, field in plan["quote_fields"].items()}
    require(
        payload["type"] == q["type"]
        and payload["quantity"] == 1
        and result["billable"] is False
    )
    credits = result["credits"]
    usd = result["usd"]
    require(
        type(credits) is int
        and credits > 0
        and type(usd) in (float, int)
        and math.isfinite(usd)
        and usd > 0
    )
    require(type(result["affordable"]) is bool)
    return dict(credits=credits, usd=usd, affordable=result["affordable"])


class MediaDenied(ValueError):
    """Local refusal before a billable generation submission."""


def approved_generation(policy, body, account, node, ref):
    request = {k: v for k, v in body.items() if k != "approval"}
    signed = secure.verify(policy["approver"], "gbk-media-approval-v1", body["approval"])
    exp = signed["expires"]
    require(type(exp) is int and time.time() < exp <= time.time() + 180
            and re.fullmatch("[a-f0-9]{32}", ref))
    require(signed == approval(account, node, ref, request, signed["quote"], exp))
    return signed


def reserve(db, account, ref, credits, limit):
    # Commit before the wire call. Ambiguous submissions still consume the reservation.
    require(not db.in_transaction)
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS media_spend(account TEXT,ref TEXT,stamp INTEGER,credits INTEGER,PRIMARY KEY(account,ref))"
        )
        now = int(time.time())
        used = db.execute(
            "SELECT coalesce(sum(credits),0) FROM media_spend WHERE account=? AND stamp>?",
            (account, now - 86400),
        ).fetchone()[0]
        if used + credits > limit:
            raise MediaDenied("media_daily")
        db.execute(
            "INSERT INTO media_spend VALUES (?,?,?,?)", (account, ref, now, credits)
        )


def has_object(db, account, body):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='media_objects'").fetchone():
        return False
    action = body["action"]
    name = str(body["job_id" if action == "status" else "asset_id"])
    return db.execute("SELECT 1 FROM media_objects WHERE account=? AND kind=? AND id=?",
                      (account, action, name)).fetchone() is not None


def run(plan, keys, policy, body, account, node, ref, deadline, db, exchange):
    action = validate(body, policy, plan)

    def select(template):
        return {
            k: body[v[1:]] if type(v) is str and v.startswith("@") else v
            for k, v in template.items()
        }

    def call(op, fields=None, suffix="", offset=None):
        require(time.time() < deadline)
        method, path = plan["routes"][op].split()
        if op == "status":
            path = path.replace("{job_id}", suffix)
        if op == "asset":
            path = path.replace("{asset_id}", suffix)
        require(re.fullmatch(r"/[A-Za-z0-9_/-]+", path))
        nonce = hashlib.sha256(secure.encode([node, account, ref])).hexdigest()
        path, headers, raw, blocked = authorize(
            plan, keys, nonce, fields or {}, plan["path"] + path
        )
        if method == "GET":
            raw = None
        if op not in ("image", "video"):
            headers.pop(plan["reference"], None)
        if offset is not None:
            headers.update(
                {
                    "Accept": "application/octet-stream",
                    "Range": f"bytes={offset}-{offset + CHUNK - 1}",
                }
            )
        result = exchange(
            plan["host"], path, headers, raw, deadline, method=method, offset=offset
        )
        return filtered(result, blocked)

    if action == "models":
        result = call(action)
        output = {}
        for kind in ("image", "video"):
            names = result[kind][plan["model_list"]]
            require(
                type(names) is list
                and all(type(n) is str and re.fullmatch(MODEL, n) for n in names)
            )
            output[kind] = names
        require(len(secure.encode(output)) < 32000)
        return output
    db.execute(
        "CREATE TABLE IF NOT EXISTS media_objects(account TEXT,kind TEXT,id TEXT,PRIMARY KEY(account,kind,id))"
    )
    if action in ("asset", "status"):
        name = str(body["job_id" if action == "status" else "asset_id"])
        if not has_object(db, account, body):
            raise MediaDenied("media_access")
        if action == "asset":
            data = call(action, suffix=name, offset=body["offset"])
            require(
                set(data) == {"base64", "offset", "total"}
                and data["offset"] == body["offset"]
            )
            return data
        result = call(action, suffix=name)
        require(result[plan["result_fields"]["job"]] == name)
    else:
        q = spec(body, policy)
        payload = select(plan["estimate_fields"])
        if "duration_seconds" in q:
            payload["duration_seconds"] = q["duration_seconds"]
        if action == "estimate":
            return quote(call(action, payload), q, plan)
        signed = approved_generation(policy, body, account, node, ref)
        exp = signed["expires"]
        price = quote(call("estimate", payload), q, plan)
        if not (
            secure.encode(price) == secure.encode(signed["quote"])
            and price["affordable"]
            and price["credits"] <= policy["limit"]
            and time.time() < exp
        ):
            raise MediaDenied("media_quote")
        fields = select(plan["submit_fields"][q["type"]])
        deadline = min(deadline, exp)
        reserve(db, account, ref, price["credits"], policy["daily"])
        result = call(q["type"], fields)
        require(result[plan["result_fields"]["type"]] == q["type"])
    result = {k: result[v] for k, v in plan["result_fields"].items()}
    job = result["job"]
    require(re.fullmatch(plan["job_pattern"], job))
    require(result["status"] in plan["job_states"])
    require(
        result["type"] in policy["models"]
        and type(result["cost"]) is int
        and result["cost"] >= 0
    )
    ids = [a["id"] for a in result["items"]]
    require(len(ids) <= 4 and all(type(i) is int and 0 < i < 2**63 for i in ids))
    with db:
        if action == "generate":
            # Never release a reservation on a lower or ambiguous response. Charge
            # any provider-reported overrun against the next rolling-window check.
            db.execute(
                "UPDATE media_spend SET credits=max(credits,?) WHERE account=? AND ref=?",
                (min(result["cost"], 1000001), account, ref),
            )
        db.execute(
            "INSERT OR IGNORE INTO media_objects VALUES (?,'status',?)", (account, job)
        )
        for i in ids:
            db.execute(
                "INSERT OR IGNORE INTO media_objects VALUES (?,'asset',?)",
                (account, str(i)),
            )
    return dict(
        job_id=job,
        type=result["type"],
        status=result["status"],
        credits_charged=result["cost"],
        assets=ids,
        **(
            {"estimate_exceeded": result["cost"] > price["credits"]}
            if action == "generate"
            else {}
        ),
    )


def read_chunk(response, offset, keys):
    require(response.status == 206)
    match = re.fullmatch(
        r"bytes ([0-9]+)-([0-9]+)/([0-9]+)", response.getheader("Content-Range", "")
    )
    require(match)
    start, end, total = map(int, match.groups())
    require(
        start == offset
        and offset < total <= 2**31
        and end == min(total, offset + CHUNK) - 1
    )
    raw = response.read(CHUNK + 1)
    require(len(raw) == end - start + 1 and all(k.encode() not in raw for k in keys))
    return dict(base64=base64.b64encode(raw).decode(), offset=start, total=total)
