import base64
import hashlib
import json
import time
from pathlib import Path

from nacl.public import SealedBox
from nacl.signing import VerifyKey

from .diagnostics import event, rejected
from .provider_catalog import check_box
from .policy import ID, PROFILES, decode, require


CHAT_FORMAT = "gbk-sealed-chat-v2"
ROUTE = ("tenant", "project", "account", "operation", "node", "id", "expires_at")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def message(scope, value):
    return b"GateByKey/1/" + scope.encode("ascii") + b"\0" + encode(value)


def sign(key, scope, value):
    return {"data": value, "signature": key.sign(message(scope, value)).signature.hex()}


def verify(public, scope, packet):
    require(type(packet) is dict and set(packet) == {"data", "signature"})
    VerifyKey(bytes.fromhex(public)).verify(message(scope, packet["data"]), bytes.fromhex(packet["signature"]))
    return packet["data"]


def seal(public, credentials):
    return SealedBox(VerifyKey(bytes.fromhex(public)).to_curve25519_public_key()).encrypt(encode(credentials))


def open_credentials(key, ciphertext):
    return decode(SealedBox(key.to_curve25519_private_key()).decrypt(ciphertext).decode())


def sealed_field(public, kind, value):
    encrypted = seal(public, {"format": CHAT_FORMAT, "kind": kind, **value})
    return base64.b64encode(encrypted).decode("ascii")


def check_field(value):
    require(type(value) is str and 96 <= len(value) <= 57000)
    binary = base64.b64decode(value, validate=True)
    require(base64.b64encode(binary).decode("ascii") == value)
    return binary


def chat_job(data):
    require(data["operation"]=="chat")
    return sealed_job(data)


def sealed_job(data):
    """Only routable metadata goes to the relay. The VDS fills the body locally."""
    require(data["operation"] in ("chat","media") and set(data) == set(ROUTE) | {"input"})
    require(type(data["input"]) is dict and set(data["input"]) == {"sealed"})
    check_field(data["input"]["sealed"])
    path, content_type = PROFILES[data["operation"]]
    return {**{k:data[k] for k in ROUTE if k != "node"}, "version":1, "method":"POST",
            "path":path, "content_type":content_type, "body":""}


def authorize(packet, config):
    """Match the gateway's actual wire request to an independently signed intent."""
    require(set(packet) == {"approval", "job"})
    job = packet["job"]
    profile = config["accounts"][job["account"]]
    require(bytes.fromhex(profile["signer"]) != bytes.fromhex(config["node"]))
    data = verify(profile["signer"], "intent", packet["approval"])
    binding = {"tenant", "project", "account", "operation", "id", "expires_at"}
    require(set(data) == binding | {"input", "node"})
    require(data["node"] == config["node"])
    require(all(data[name] == job[name] for name in binding))
    require(ID.fullmatch(data["id"]) and job["operation"] == profile["operation"])
    require(type(data["expires_at"]) is int and time.time() < data["expires_at"] <= time.time() + 120)
    inputs = data["input"]
    if job["operation"] in ("chat","media"):
        require(job == sealed_job(data))
        return config
    require(job["operation"] in PROFILES and job["operation"].endswith(".checkout"))
    require(set(inputs) == {"amount_minor", "currency", "success_url", "cancel_url", "callback_url"})
    for field in ("success_url", "cancel_url", "callback_url"):
        require(inputs[field] == profile[field])
    # The independently authorized order is never taken from an unsigned cloud field.
    order = {"account": data["account"], "amount_minor": inputs["amount_minor"], "currency": inputs["currency"]}
    return {**config, "orders": {job["id"]: order}, **{f: profile[f] for f in ("success_url", "cancel_url", "callback_url")}}


def execute_signed(packet, config, key, *, defer_completion=False):
    from .executor import execute
    result = {"status": "denied"}
    try:
        require(config["node"] == key.verify_key.encode().hex())
        local = authorize(packet, config)
        job = packet["job"]
        if job["operation"] in ("chat","media"):
            data = packet["approval"]["data"]
            box = open_credentials(key, check_field(data["input"]["sealed"]))
            require(box["format"] == CHAT_FORMAT and box["kind"] == "request"
                    and box["route"] == {k:data[k] for k in ROUTE})
            job = {**job, "body":encode(box["input"]).decode()}
        # No private material is opened until both the application signature and
        # the local request profile have been checked.
        def credentials(account):
            encrypted = Path(local["secret_dir"]) / (account + ".box")
            sealed = encrypted.read_bytes()
            if sealed.startswith(b"GateByKey/Transit/1\n"):
                from .openbao import open_box
                sealed = open_box(account, sealed)
            value = open_credentials(key, sealed)
            require(value["account"] == account and value["project"] == config["project"])
            check_box(local["accounts"][account], value)
            return value["credentials"]
        outcome = execute(encode(job), local, local["state"], credential_reader=credentials,
                          defer_completion=defer_completion, sealed_chat=job["operation"] == "chat")
        if job["operation"] in ("chat","media"):
            # Never keep plaintext in the outgoing object, including on encryption failure.
            if outcome["status"] == "completed":
                result = {"status":"unavailable"}
                encrypted = sealed_field(local["accounts"][job["account"]]["signer"], "response",
                                         {"approval":digest(packet["approval"]), "result":outcome})
                check_field(encrypted)
                result = {"status":"completed", "sealed":encrypted}
            else:
                result = {"status":outcome["status"]}
        else:
            result = outcome
    except Exception:
        if result["status"] == "unavailable":
            event("reply_sealing_failed")
        else:
            rejected("signed_operation_rejected" if config.get("accounts") else "grant_unavailable")
    return sign(key, "reply", {"approval": digest(packet.get("approval")), "result": result})
