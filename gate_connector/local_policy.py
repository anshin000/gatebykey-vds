"""Validate the local grant before asking for a credential and at every reload."""
import re
from urllib.parse import urlsplit

from nacl.signing import VerifyKey

from .policy import origin, require
from .provider_catalog import resolve,DEFAULTS
from .plan_data import PLANS


def dns_origin(value):
    parsed = origin(value)
    require(parsed.port is None and parsed.hostname and value == "https://" + parsed.hostname)
    labels = parsed.hostname.split(".")
    require(1 < len(labels) and len(parsed.hostname) <= 253)
    require(all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels))
    require(re.fullmatch("[a-z]{2,63}", labels[-1]))
    require(labels[-1] not in ("local", "localhost", "internal", "invalid", "test", "example", "onion", "arpa"))


def check_profile(profile):
    common = {"origin", "operation", "signer", "max_calls"}
    operation = profile["operation"]
    dns_origin(profile["origin"])
    if "provider" in profile:
        common.add("provider")
        if "provider_record" in profile:
            common.add("provider_record")
        resolve(profile)
    require(type(profile["max_calls"]) is int and profile["max_calls"] > 0)
    require(VerifyKey(bytes.fromhex(profile["signer"])).encode().hex() == profile["signer"])
    if "usd_budget" in profile:
        from . import usd
        usd.validate(profile)
        common.add("usd_budget")
        if operation == "chat":
            common.add("usd_rates")
            require("vision_models" not in profile)
    if operation=="media":
        from .media import check_policy
        require("provider" in profile and set(profile)==common|{"policy"})
        check_policy(profile["policy"],profile["signer"])
        return
    if operation == "chat":
        require(set(profile) - {"vision_models"} == common | {"models", "max_tokens"})
        require(type(profile["max_tokens"]) is int and profile["max_tokens"] > 0)
        models = profile["models"]
        require(type(models) is list and models and all(type(m) is str and m.strip() == m and m for m in models))
        if "vision_models" in profile:
            from .vision import check_vision_models
            check_vision_models(profile)
        return
    require(operation.endswith(".checkout") and operation in DEFAULTS)
    plan=PLANS[DEFAULTS[operation]]
    legacy=plan["legacy"]
    require(set(profile) - {"max_total_minor"} == common | {"checkout_origin", "max_amount_minor", "currencies",
                                     "success_url", "cancel_url", "callback_url"})
    dns_origin(profile["checkout_origin"])
    if plan.get("checkout"):
        require(profile["origin"] == "https://"+plan["host"])
        require(profile["checkout_origin"] == "https://"+plan["checkout"])
    if not legacy["callback"]:
        require(profile["callback_url"] == "")
    for name in ("success_url", "cancel_url", "callback_url"):
        if name == "callback_url" and not legacy["callback"]:
            continue
        url = profile[name]
        parsed = urlsplit(url)
        require(url.startswith("https://") and parsed.hostname and not parsed.username and not parsed.password)
        require(not parsed.fragment and not any(ch.isspace() for ch in url))
    currencies = profile["currencies"]
    require(type(currencies) is list and currencies and all(re.fullmatch("[A-Z]{3}", c) for c in currencies))
    if "max_total_minor" in profile:
        budgets = profile["max_total_minor"]
        require(type(budgets) is dict and set(budgets) == set(currencies))
        require(all(type(amount) is int and 0 < amount < 2**63 for amount in budgets.values()))
    if "currencies" in legacy:
        require(set(currencies)<=set(legacy["currencies"]))
    require(type(profile["max_amount_minor"]) is int and profile["max_amount_minor"] > 0)
