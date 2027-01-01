"""Independent connector policy. Catalog records can select only reviewed transports."""
import hashlib
import json
import re
from types import MappingProxyType

from .provider_data import DATA, SHA256

CHAT = "chat-v1"
DEFAULTS = {"media":"contentgenerator", "chat": "openai", "stripe.checkout": "stripe", "betatransfer.checkout": "betatransfer"}
# Snapshots used for existing signed imports keep their original required entries.
BASE_PINS = {
    "arliai": ("chat-v1", "api.arliai.com", "/v1/chat/completions"),
    "betatransfer": ("betatransfer-checkout-v1", None, "/api/payment"),
    "contentgenerator": ("generation-v1", "contentgenerator.aigirlfactory.com", "/api/gf/generation-api/v1"),
    "deepseek": ("chat-v1", "api.deepseek.com", "/chat/completions"),
    "minimax": ("chat-v1", "api.minimax.io", "/v1/chat/completions"),
    "nowpayments": ("nowpayments-invoice-v1", "api.nowpayments.io", "/v1/invoice"),
    "onecapital": ("onecapital-order-v1", "api.1capital.capital", "/v1/orders"),
    "openai": ("chat-v1", "api.openai.com", "/v1/chat/completions"),
    "stripe": ("stripe-checkout-v1", "api.stripe.com", "/v1/checkout/sessions"),
    "zai": ("chat-v1", "api.z.ai", "/api/coding/paas/v4/chat/completions"),
}
PINS = {
    **BASE_PINS,
    "arka": ("chat-v1", "api.builditomi.com", "/v1/chat/completions"),
    "anthropic": ("anthropic-messages-v1", "api.anthropic.com", "/v1/messages"),
    "gemini": ("chat-v1", "generativelanguage.googleapis.com", "/v1beta/openai/chat/completions"),
    "groq": ("chat-v1", "api.groq.com", "/openai/v1/chat/completions"),
    "mistral": ("chat-v1", "api.mistral.ai", "/v1/chat/completions"),
    "xai": ("chat-v1", "api.x.ai", "/v1/chat/completions"),
}
LIMIT = 65536
RESERVED = {host for _, host, _ in PINS.values()} | {"checkout.stripe.com", "merchant.betatransfer.io"}


def _check(ok):
    if not ok:
        raise ValueError("Unapproved provider record or destination")


def _unique(pairs):
    value = dict(pairs)
    _check(len(value) == len(pairs))
    return value


def _dns(host):
    _check(type(host) is str and len(host) <= 253)
    _check(re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host))
    _check(host.split(".")[-1] not in {"local", "localhost", "internal", "invalid", "test", "example", "onion", "arpa"})


def validate_record(item):
    _check(type(item) is dict)
    code = item.get("id")
    _check(type(code) is str and re.fullmatch(r"[a-z][a-z0-9-]{1,39}", code))
    keys = {"schema", "id", "name", "version", "status", "host", "path", "protocol"}
    if code == "contentgenerator":
        keys.add("operations")
        paths = json.dumps(item["operations"], sort_keys=True, separators=(",", ":")).encode()
        _check(hashlib.sha256(paths).hexdigest() == "85e181cc77c9fc48cea1995eccde9611a89d256f8c576a355e438e446c730ac6")
    if code in ("stripe", "betatransfer"):
        keys.add("checkout_host")
        _check(item.get("checkout_host") == ("checkout.stripe.com" if code == "stripe" else None))
    _check(set(item) == keys and type(item["schema"]) is int and item["schema"] == 1)
    _check(type(item["name"]) is str and item["name"] == item["name"].strip()
           and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .-]{0,59}", item["name"]))
    _check(type(item["version"]) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", item["version"]))
    _check(item["status"] in ("maintained", "community", "experimental"))
    if code in PINS:
        _check((item["protocol"], item["host"], item["path"]) == PINS[code])
    else:
        _dns(item["host"])
        _check(item["host"] not in RESERVED and item["protocol"] == CHAT and item["status"] != "maintained")
        _check(item["path"] in ("/v1/chat/completions", "/chat/completions"))
    return item


def load(raw, expected):
    _check(type(raw) is bytes and 0 < len(raw) <= LIMIT and hashlib.sha256(raw).hexdigest() == expected)
    data = json.loads(raw.decode("ascii"), object_pairs_hook=_unique)
    _check(type(data) is dict and set(data) == {"version", "schema", "providers"})
    _check(type(data["schema"]) is int and data["schema"] == 1)
    _check(type(data["version"]) is str and re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}(-rc\.[0-9]{1,6})?", data["version"]))
    _check(type(data["providers"]) is list and 1 <= len(data["providers"]) <= 128)
    result, hosts, names = {}, set(), set()
    for item in data["providers"]:
        validate_record(item)
        _check(item["id"] not in result and item["host"] not in hosts and item["name"].lower() not in names)
        result[item["id"]] = MappingProxyType(item)
        hosts.add(item["host"])
        names.add(item["name"].lower())
    _check(BASE_PINS.keys() <= result.keys() and list(result) == sorted(result))
    return MappingProxyType(result)


CATALOG = load(DATA, SHA256)
CHAT_BASES = MappingProxyType({
    k: "https://" + v["host"] + v["path"].removesuffix("/chat/completions")
    for k, v in CATALOG.items() if v["protocol"] == CHAT
})


def profiles():
    # The signed v1 chat wire path is stable, independent of the final HTTPS path.
    return {op: (CATALOG[k]["path"], "application/json" if op in ("chat","media") else "application/x-www-form-urlencoded")
            for op, k in DEFAULTS.items()}


def resolve(profile):
    """Only locally approved profiles enter here. The relay cannot supply a record."""
    operation = profile["operation"]
    default = DEFAULTS[operation]
    code = profile.get("provider", default)
    if operation=="media":_check("provider" in profile)
    if "provider_record" in profile:
        item = validate_record(profile["provider_record"])
        _check(item["id"] == code and code not in PINS and item["protocol"] == CHAT)
    else:
        _check(type(code) is str and code in CATALOG)
        item = CATALOG[code]
    _check(item["protocol"] == CATALOG[default]["protocol"])
    if "provider" in profile:
        if item["host"] is not None:
            _check(profile["origin"] == "https://" + item["host"])
        else:
            _check(profile["origin"].startswith("https://"))
            host = profile["origin"][8:]
            _dns(host)
            _check(host not in RESERVED or host == "merchant.betatransfer.io")
        if operation.endswith(".checkout"):
            if item["checkout_host"] is None:
                _check(profile["checkout_origin"].startswith("https://"))
                _dns(profile["checkout_origin"][8:])
            else:
                _check(profile["checkout_origin"] == "https://" + item["checkout_host"])
    return item


def binding(profile):
    record = resolve(profile)
    policy = json.dumps(profile, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    return dict(policy_sha256=hashlib.sha256(policy).hexdigest(),
                provider=profile.get("provider"), protocol=record["protocol"], path=record["path"],
                origin=profile["origin"], checkout=profile.get("checkout_origin"), signer=profile["signer"])


def check_box(profile, value):
    if "binding" in value or "provider" in profile:
        _check(value.get("binding") == binding(profile))
    if "profile" in value:
        _check(value["profile"] == profile)


def signed_catalog(raw, expected, public, signature):
    from nacl.signing import VerifyKey
    _check(len(raw) <= LIMIT and len(signature) == 64 and re.fullmatch("[0-9a-f]{64}", public))
    VerifyKey(bytes.fromhex(public)).verify(b"GateByKey/providers/v1\0" + raw, signature)
    return load(raw, expected)
