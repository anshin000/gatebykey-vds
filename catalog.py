"""GateByKey Cloud customer credentials. Only the local owner dialog accepts a provider secret."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import secrets
import sys
import time
from urllib.parse import urlsplit
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import cloud
import connect
import owner
from channel import emit, read, write
from integrate import need, Review, runtime

# Read this release's data without importing a second copy of the connector SDK.
import ast


def catalog():
    node = ast.parse((ROOT / "gate_connector/provider_data.py").read_text())
    content = ast.literal_eval(node.body[-1].value)
    need(
        hashlib.sha256(content).hexdigest()
        == "42018b3c1e47df5627b0a25251ac9a9a83d0f3f1d5f532f591368254e11719c5",
        "catalog_changed",
    )
    return {p["id"]: p for p in json.loads(content)["providers"]}


PROVIDERS = catalog()


class Channel:
    @staticmethod
    def cloud_call(sdk, action, packet, token=None):
        data = runtime.bridge.cloud_exchange(
            action=action, body=sdk.encode(packet), token=token, catalog=True
        )
        return sdk.decode(data.decode())


def pins():
    values = [
        (ROOT / ("catalog-" + name + ".pub")).read_text().strip()
        for name in ("router", "authority")
    ]
    need(
        all(re.fullmatch("[a-f0-9]{64}", v) for v in values) and len(set(values)) == 2,
        "invalid_pins",
    )
    need(
        not set(values).intersection(
            {
                (ROOT / f).read_text().strip()
                for f in (
                    "cloud.pub",
                    "authority.pub",
                    "wif-router.pub",
                    "wif-authority.pub",
                )
            }
        ),
        "reused_pin",
    )
    return values


def profile(args):
    record = PROVIDERS[args.provider]
    policy = {}
    if record["protocol"] == "generation-v1":
        model = kind = "media"
        maximum = 1
        models = {k: getattr(args, k + "_model", None) for k in ("image", "video")}
        models = {k: v for k, v in models.items() if v}
        limit = getattr(args, "max_credits", 0)
        daily = getattr(args, "daily_credits", 0)
        approver = getattr(args, "approval_public", "")
        need(
            models
            and all(
                re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,159}", v)
                and v.lower() != "auto"
                for v in models.values()
            ),
            "explicit_media_model_required",
        )
        need(
            (limit == daily == 0 and not approver)
            or (
                1 <= limit <= daily <= 1000000
                and re.fullmatch("[0-9a-f]{64}", approver)
            ),
            "approval_and_credit_limits_required",
        )
        policy = dict(models=models, limit=limit, daily=daily, approver=approver)
    elif record["protocol"] in ("chat-v1", "anthropic-messages-v1"):
        need(
            args.model
            and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9/_.:-]{0,117}", args.model)
            and 1 <= args.max_tokens <= 4096,
            "chat_model_required",
        )
        model = args.model
        maximum = args.max_tokens
        kind = "chat"
    else:
        urls = [args.success_url, args.cancel_url, args.callback_url]
        need(
            all(
                u
                and re.fullmatch(
                    r"https://(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,63}/[A-Za-z0-9_/.~-]*", u
                )
                and len(u) <= 200
                for u in urls
            )
            and len({urlsplit(u).hostname for u in urls}) == 1,
            "three_same_host_https_urls_required",
        )
        need(
            args.currency
            and re.fullmatch("[A-Z]{3}", args.currency)
            and args.max_minor
            and 1 <= args.max_minor <= 100000000,
            "currency_and_max_minor_required",
        )
        policy = dict(
            success_url=urls[0],
            cancel_url=urls[1],
            callback_url=urls[2],
            currency=args.currency,
            maximum=args.max_minor,
        )
        model = kind = "checkout"
        maximum = 1
    need(args.max_calls is None or 1 <= args.max_calls <= 5000, "invalid_call_limit")
    return dict(
        provider=args.provider,
        operation=args.provider + "." + kind,
        model=args.provider + ":" + model,
        max_tokens=maximum,
        max_calls=args.max_calls,
        policy=policy,
    )


def options(config):
    record = PROVIDERS[config["provider"]]
    endpoint = record["host"] or "merchant.betatransfer.io"
    summary = endpoint + "  ·  " + config["model"] + "\n"
    if record["protocol"] == "generation-v1":
        p = config["policy"]
        summary += "\n".join(f"{k}: {v}" for k, v in p["models"].items())
        summary += f"\nEstimate caps: {p['limit']} credits/job, {p['daily']}/24h"
        summary += "\n" + (
            "Approval key "
            + hashlib.sha256(bytes.fromhex(p["approver"])).hexdigest()[:20]
            if p["limit"]
            else "Read only"
        )
    elif config["policy"]:
        p = config["policy"]
        summary += f"{p['currency']}  ≤ {p['maximum']} minor units\n" + "\n".join(
            p[k] for k in ("success_url", "cancel_url", "callback_url")
        )
    else:
        summary += f"{config['max_tokens']} output tokens"
    summary += " · Cloud profile 10/min · 5000/24h"
    if config["max_calls"]:
        summary += " · total " + str(config["max_calls"])
    return dict(pin=pins()[1], summary=summary)


def register(home, settings):
    need(os.environ.get("DISPLAY"), "owner_desktop_required")
    anchor, pin = pins()
    sdk = connect.load(
        home, install=True, pinned_archive=runtime.bridge.cloud_exchange(catalog=True)
    )
    key = sdk.SigningKey.generate()
    temporary = sdk.SigningKey.generate()
    token = secrets.token_urlsafe(32)
    fields = dict(
        signer=key.verify_key.encode().hex(),
        pairing=temporary.verify_key.encode().hex(),
        project=str(uuid4()),
        account=str(uuid4()),
        node=anchor,
        expires=int(time.time()) + 90,
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
    )
    fields.update(
        {k: settings[k] for k in ("provider", "model", "max_tokens", "max_calls")}
    )
    packet = cloud.registration(sdk, key, fields)
    try:
        answer = Channel.cloud_call(sdk, "register", packet)
    except cloud.HTTPError as error:
        if error.code == 409:
            raise Review("cloud_free_registration_paused") from None
        if error.code == 429:
            raise Review("cloud_profile_or_rate_limit") from None
        raise Review("registration_unconfirmed") from None
    node, proof, seed = cloud.verify_binding(sdk, packet, answer, temporary, pin=pin)
    del temporary
    cfg = dict(
        **settings,
        tenant=proof["tenant"],
        account=fields["account"],
        project=fields["project"],
        node=node,
    )
    write(home / "app.key", key.encode(), new=True)
    emit(home / "client.json", cfg, mode=0o600, new=True)
    emit(home / "binding.json", dict(token=token), mode=0o600, new=True)
    ctx = sdk, (cfg, key, token, None)
    try:
        until = owner.confirm(ctx, "activate", Channel, seed, catalog=options(cfg))
        del seed
        cloud.storage(ctx, bridge=Channel)
    except (Exception, KeyboardInterrupt):
        try:
            cloud.revoke(ctx, bridge=Channel)
        except Exception:
            raise Review("revocation_unconfirmed_use_revoke") from None
        connect.cleanup(home)
        raise Review("activation_cancelled_or_failed_binding_revoked") from None
    return dict(
        state="connected",
        provider=cfg["provider"],
        storage="verified",
        provider_called=False,
        daily_confirmation=until is not None,
    )


def invoke(ctx, body, order=None):
    from gate_connector.secure import open_credentials

    sdk, (cfg, key, token, _) = ctx
    payment = cfg["operation"].endswith(".checkout")
    if cfg["operation"].endswith(".media"):
        need(
            type(body) is dict
            and body.get("action")
            in ("models", "status", "asset", "estimate", "generate"),
            "check_media_action",
        )
        if body["action"] == "generate":
            need(
                type(order) is str
                and re.fullmatch("[0-9a-f]{32}", order)
                and "approval" in body,
                "separate_approval_required",
            )
        else:
            need(order is None, "unexpected_order")
    elif payment:
        need(
            type(order) is str and re.fullmatch("[a-f0-9]{32}", order),
            "supply_stable_32_hex_order_id",
        )
        need(
            type(body) is dict
            and body.get("currency") == cfg["policy"]["currency"]
            and type(body.get("amount_minor")) is int
            and 0 < body["amount_minor"] <= cfg["policy"]["maximum"],
            "check_payment_policy",
        )
    else:
        need(
            order is None
            and type(body) is dict
            and set(body) == {"model", "max_tokens", "messages"}
            and cfg["model"] == cfg["provider"] + ":" + body["model"]
            and type(body["max_tokens"]) is int
            and 1 <= body["max_tokens"] <= cfg["max_tokens"],
            "check_chat_policy",
        )
    route = {k: cfg[k] for k in ("node", "account", "project", "operation", "tenant")}
    if cfg["operation"].endswith(".media") and body["action"] == "generate":
        route["operation"] = cfg["provider"] + ".generate"
    route.update(expires_at=int(time.time()) + 90, id=order or uuid4().hex)
    secret = sdk.seal(cfg["node"], dict(route=route, body=body))
    need(len(secret) <= 42000, "payload_too_large")
    packet = sdk.sign(
        key,
        "intent",
        dict(**route, input=dict(sealed=base64.b64encode(secret).decode())),
    )
    ack = Channel.cloud_call(sdk, "submit", packet, token)
    need(ack == {"status": "accepted"}, "submission_unconfirmed")
    result = sdk.sign(
        key,
        "gbk-cloud-result-v1",
        dict(
            account=cfg["account"],
            node=cfg["node"],
            ref=route["id"],
            expires=int(time.time()) + 60,
        ),
    )
    signed = Channel.cloud_call(sdk, "result", result, token)["reply"]
    data = sdk.verify(cfg["node"], "gbk-catalog-result-v1", signed)
    value = open_credentials(key, bytes.fromhex(data["sealed"]))
    need(data["approval"] == value["approval"] == sdk.digest(packet), "wrong_response")
    return dict(state="completed", result=value["result"])


def run(args):
    import fcntl

    need(
        sys.flags.isolated and sys.dont_write_bytecode and sys.version_info >= (3, 12),
        "use_python_3_12_with_-IB",
    )
    need(
        not any(
            os.environ.get(k)
            for k in ("SSLKEYLOGFILE", "SSL_CERT_DIR", "SSL_CERT_FILE")
        ),
        "check_tls_environment",
    )
    parent = connect.private(connect.private(Path.home() / ".gatebykey") / "catalog")
    root = Path.cwd().resolve()
    need(
        not root.is_relative_to(parent) and not parent.is_relative_to(root),
        "separate_home_required",
    )
    home = parent / (
        args.provider + "-" + hashlib.sha256(os.fsencode(root)).hexdigest()
    )
    fd = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH if args.action == "invoke" else fcntl.LOCK_EX)
        if args.action == "register" and not home.exists():
            settings = profile(args)
            home.mkdir(mode=0o700)
            try:
                return register(home, settings)
            except (Exception, KeyboardInterrupt):
                if home.exists() and not (home / "binding.json").exists():
                    connect.cleanup(home)
                raise
        need(home.is_dir(), "missing_binding")
        runtime.bridge.protected(home, directory=True)
        sdk = runtime.bridge.load_sdk(home / "sdk", cloud=True)
        config = sdk.decode(read(home / "client.json", private=True).decode())
        need(config["provider"] == args.provider, "wrong_provider")
        if args.action == "register":
            need(
                all(config[k] == v for k, v in profile(args).items()),
                "existing_policy_differs",
            )
        key = sdk.private(home / "app.key")
        token = sdk.decode(read(home / "binding.json", private=True).decode())["token"]
        ctx = sdk, (config, key, token, None)
        if args.action in ("invoke", "plan", "submit-approved"):
            raw = sys.stdin.buffer.read(42001)
            need(0 < len(raw) <= 42000, "payload_too_large")
            body = sdk.decode(raw.decode())
            if args.action != "invoke":
                need(
                    config["operation"].endswith(".media") and args.order is None,
                    "media_binding_required",
                )
                if args.action == "submit-approved":
                    need(
                        set(body) == {"body", "order"}
                        and body["body"]["action"] == "generate",
                        "signed_request_required",
                    )
                    return invoke(ctx, body["body"], body["order"])
                need(
                    set(body)
                    in (
                        {"type", "model", "prompt"},
                        {"type", "model", "prompt", "duration_seconds"},
                    ),
                    "invalid_plan",
                )
                spec = {k: v for k, v in body.items() if k != "prompt"}
                quote = invoke(ctx, dict(spec, action="estimate"))["result"]
                return dict(
                    account=config["account"],
                    node=config["node"],
                    request=dict(body, action="generate"),
                    quote=quote,
                )
            return invoke(ctx, body, args.order)
        if args.action == "revoke":
            cloud.revoke(ctx, bridge=Channel)
            connect.cleanup(home)
            return dict(state="revoked")
        if args.action in ("rotate", "renew", "daily-on", "daily-off"):
            daily = {"daily-on": True, "daily-off": False}.get(args.action)
            owner.confirm(
                ctx,
                "rotate" if args.action == "rotate" else "renew",
                Channel,
                daily=daily,
                catalog=options(config),
            )
        cloud.storage(ctx, bridge=Channel)
        return dict(
            state="verified",
            provider=args.provider,
            storage="verified",
            provider_called=False,
        )
    finally:
        os.close(fd)


def main():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "action",
        choices=(
            "register",
            "check",
            "invoke",
            "plan",
            "submit-approved",
            "rotate",
            "renew",
            "daily-on",
            "daily-off",
            "revoke",
        ),
    )
    parser.add_argument("provider", choices=sorted(PROVIDERS))
    for field in (
        "success-url",
        "cancel-url",
        "callback-url",
        "currency",
        "model",
        "order",
    ):
        parser.add_argument("--" + field)
    parser.add_argument("--image-model")
    parser.add_argument("--video-model")
    parser.add_argument("--max-credits", type=int, default=0)
    parser.add_argument("--daily-credits", type=int, default=0)
    parser.add_argument("--approval-public", default="")
    parser.add_argument("--max-minor", type=int)
    parser.add_argument("--max-tokens", type=int, default=256)
    parser.add_argument("--max-calls", type=int)
    try:
        result = run(parser.parse_args())
    except Review as exc:
        result = {"state": "review_required", "reason": str(exc)}
    except Exception:
        result = {
            "state": "unconfirmed",
            "reason": "check_binding_do_not_retry_an_order",
        }
    print(json.dumps(result, allow_nan=False))
    return (
        0
        if "quote" in result
        or result["state"] in ("connected", "verified", "completed", "revoked")
        else 2
    )


if __name__ == "__main__":
    raise SystemExit(main())
