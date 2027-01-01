"""Strict, locally controlled request and response profiles for the customer node."""

import json
import re
import time
from urllib.parse import parse_qsl, urlencode, urlsplit

from .provider_catalog import profiles, resolve

JSON = "application/json"
FORM = "application/x-www-form-urlencoded"
PROFILES = profiles()
FIELDS = {"version", "tenant", "project", "account", "operation", "id",
          "expires_at", "method", "path", "content_type", "body"}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,39}")


def require(valid):
    if not valid:
        raise ValueError("Rejected by local policy")


def _unique(items):
    result = dict(items)
    require(len(items) == len(result))
    return result


def decode(raw):
    obj = json.loads(raw, object_pairs_hook=_unique)
    require(type(obj) is dict)
    return obj


def origin(value):
    require(re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?", value))
    parsed = urlsplit(value)
    require(parsed.hostname and parsed.port != 0)
    return parsed


def _chat(body, profile):
    data = decode(body)
    require(set(data) == {"model", "messages", "max_tokens"})
    require(data["model"] in profile["models"])
    require(type(data["max_tokens"]) is int and 0 < data["max_tokens"] <= profile["max_tokens"])
    require(type(data["messages"]) is list and 0 < len(data["messages"]) <= 64)
    for index, msg in enumerate(data["messages"]):
        require(type(msg) is dict and set(msg) == {"role", "content"})
        require(msg["role"] in ("system", "user", "assistant"))
        if type(msg["content"]) is not str:
            from .vision import check_attachment
            require(msg["role"] == "user" and index == len(data["messages"]) - 1)
            check_attachment(msg["content"], profile, data["model"])
    return data


def _payment(job, config, profile):
    # A local approval is for exactly one order on one account, in minor units.
    approved = config["orders"][job["id"]]
    require(approved["account"] == job["account"])
    amount, currency = approved["amount_minor"], approved["currency"]
    require(type(amount) is int and 0 < amount <= profile["max_amount_minor"])
    require(currency in profile["currencies"] and re.fullmatch("[A-Z]{3}", currency))
    pairs = parse_qsl(job["body"], keep_blank_values=True, strict_parsing=True, errors="strict", max_num_fields=16)
    form = _unique(pairs)
    require(urlencode(form) == job["body"])
    from .transport import PLANS, render
    from .provider_catalog import DEFAULTS
    template=PLANS[DEFAULTS[job["operation"]]]["legacy"]
    policy=dict(currency=currency, maximum=profile["max_amount_minor"],success_url=config["success_url"],
                cancel_url=config["cancel_url"],callback_url=config.get("callback_url",""))
    expected={k:str(v) for k,v in render(template,policy,dict(amount_minor=amount,currency=currency),job["id"]).items()}
    if template.get("ordered"):
        require(list(form)==list(expected))
    require(form == expected)
    return form


def validate(job, config):
    require(type(job) is dict)
    require(set(job) == FIELDS)
    require(type(job["version"]) is int and job["version"] == 1)
    require(job["tenant"] == config["tenant"] and job["project"] == config["project"])
    require(ID.fullmatch(job["id"]) and job["method"] == "POST")
    now = int(time.time())
    require(type(job["expires_at"]) is int and now < job["expires_at"] <= now + 120)
    profile = config["accounts"][job["account"]]
    operation = job["operation"]
    require(profile["operation"] == operation)
    require(PROFILES[operation] == (job["path"], job["content_type"]))
    require(len(job["body"].encode("utf-8")) <= 32_768)
    origin(profile["origin"])
    resolve(profile)
    if operation=="media":
        from .transport import PLANS
        from .media import validate as media_validate
        fields=decode(job["body"])
        media_validate(fields,profile["policy"],PLANS[profile["provider"]])
    else:
        fields = _chat(job["body"], profile) if operation == "chat" else _payment(job, config, profile)
    return profile, fields


def project_response(operation, payload, profile):
    if operation == "chat":
        message = payload["choices"][0]["message"]
        require(message["role"] == "assistant" and type(message["content"]) is str)
        usage = {k: payload["usage"][k] for k in ("prompt_tokens", "completion_tokens")}
        require(all(type(v) is int and 0 <= v < 10**9 for v in usage.values()))
        return {"text": message["content"], "usage": usage}
    from .transport import checkout_url, PLANS
    from .provider_catalog import DEFAULTS
    origin(profile["checkout_origin"])
    return checkout_url(PLANS[DEFAULTS[operation]]["legacy"],payload,profile["checkout_origin"])
