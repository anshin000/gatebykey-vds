"""One prompt, one user VDS. No provider credential or provider envelope goes to the relay."""

import argparse
import ast
import fcntl
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
import time
from uuid import uuid4, UUID
from zipfile import ZipFile

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
import connect
from connect import app, need, Review, runtime
from channel import emit, read, write
from worker import secret_field, source_identity

FIELD = "OPENAI_API_KEY"
BOOT = """import os,subprocess,sys,tempfile
os.umask(0o077)
with tempfile.TemporaryDirectory() as t:
    data=sys.stdin.buffer
    n=int(data.readline())
    assert 0<n<500000
    path=t+'/node.zip'
    with open(path,'xb') as f:f.write(data.read(n))
    sys.exit(subprocess.run([sys.executable,'-IB',path],input=data.read()).returncode)
"""


def archive():
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr("__main__.py", read(SRC / "vds_agent.py"))
        for name in (
            "__init__",
            "node",
            "selfhost",
            "secure",
            "policy",
            "vision",
            "provider_catalog",
            "provider_data",
            "plan_data",
            "transport",
            "local_policy",
            "ledger",
            "usd",
            "executor",
            "diagnostics",
            "signing",
        ):
            path = "gate_connector/" + name + ".py"
            z.writestr(path, read(SRC / path, 200000))
    return buf.getvalue()


def agent(state, action, **args):
    host = state["vds"]
    command = ["/usr/bin/python3", "-IB", "-c", BOOT]
    if host != "local":
        need(
            re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.@-]{0,190}", host),
            "invalid_ssh_alias",
        )
        command = [
            "/usr/bin/ssh",
            "-T",
            "-a",
            "-x",
            "-o",
            "ClearAllForwardings=yes",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ConnectTimeout=12",
            host,
            shlex.join(command),
        ]
    data = dict(
        id=state["binding"],
        signer=state["signer"],
        node=state.get("node"),
        action=action,
        **args,
    )
    payload = archive()
    result = subprocess.run(
        command,
        input=str(len(payload)).encode() + b"\n" + payload + json.dumps(data).encode(),
        capture_output=True,
        timeout=85,
    )
    need(result.returncode == 0, "vds_" + action + "_failed")
    return json.loads(result.stdout.splitlines()[-1])


def control(ctx, action):
    sdk, (config, signer, token, _) = ctx
    packet = sdk.sign(
        signer,
        "own-control-v1",
        dict(
            action=action,
            account=config["account"],
            node=config["node"],
            expires=int(time.time()) + 90,
        ),
    )
    return sdk.call(connect.BASE, "free", packet, token)["state"]


def ready(state, ctx, install=None):
    sdk, (config, _, _, _) = ctx
    proof = dict(
        account=config["account"],
        project=config["project"],
        nonce=secrets.token_hex(24),
    )
    receipt = agent(
        state, "check" if install is None else "install", **proof, **(install or {})
    )
    need(
        sdk.verify(config["node"], "own-ready-v1", receipt) == proof,
        "node_proof_failed",
    )
    for _ in range(12):
        if control(ctx, "check") == "connected":
            return
        time.sleep(2)
    raise Review("vds_not_polling")


def remove(root, index, state, home, ctx):
    if ctx is not None:
        need(control(ctx, "revoke") == "revoked", "check_remote_revocation")
    action = "remove" if state.get("node") else "discard"
    need(agent(state, action) == {"removed": True}, "check_local_revocation")
    marker = root / app.PACKAGE / "connection.id"
    if marker.is_file() and read(marker) == home.name.encode():
        marker.unlink()
    index.unlink(missing_ok=True)
    connect.cleanup(home)


def budget_options(path, model):
    if path is None:
        return {}
    from gate_connector import policy, usd
    try:
        options = policy.decode(read(path.absolute(), 8192))
        policy.require(set(options) == {"usd_budget", "usd_rates"})
        usd.validate(dict(operation="chat", models=[model], **options))
        return options
    except Exception:
        raise Review("check_usd_budget_and_model_rates") from None


def register(args, root, index, home, state):
    need(args.vds and args.vds != "local" or args.here, "select_vds_or_here")
    need(
        1 <= args.max_tokens <= 4096 and 2 <= args.max_calls <= 100000, "invalid_limits"
    )
    need(
        (args.move and args.probe and args.from_dotenv)
        or (not args.move and not args.from_dotenv),
        "move_requires_explicit_probe_and_dotenv",
    )
    snapshot, plan = connect.inspect(root, FIELD, args.max_tokens)
    for _, before, _, _ in snapshot[0]:
        need(
            not any(
                isinstance(n, ast.keyword) and n.arg == "base_url"
                for n in ast.walk(ast.parse(before.decode()))
            ),
            "custom_origin_not_supported",
        )
    need(re.fullmatch("[a-zA-Z0-9_.:-]{1,120}", plan["model"]), "unsupported_model")
    budget = budget_options(getattr(args, "usd_budget", None), plan["model"])
    source = root / ".env"
    need(not os.environ.get(FIELD), "unset_app_provider_key_before_install")
    names = (
        "OPENAI_BASE_URL",
        "OPENAI_API_BASE",
        "AZURE_OPENAI_ENDPOINT",
        "OPENAI_API_TYPE",
    )
    need(not any(os.environ.get(k) for k in names), "custom_origin_not_supported")
    if args.from_dotenv:
        identity = source_identity(source)
        before = read(source, private=True)
        need(source_identity(source) == identity, "credential_changed")
        need(
            not re.search(
                rb"(?im)^\s*(?:export\s+)?(?:OPENAI_BASE_URL|OPENAI_API_BASE|OPENAI_API_TYPE|AZURE_OPENAI_ENDPOINT)\s*=",
                before,
            ),
            "custom_origin_not_supported",
        )
        value, clean = secret_field(before, FIELD, True)
        need(
            re.fullmatch("sk-[A-Za-z0-9_-]{16,480}", value)
            and not value.startswith(("sk-ant-", "sk-keyguard-")),
            "openai_provider_key_required",
        )
    sdk = connect.load(home, install=True)
    key = sdk.SigningKey.generate()
    write(home / "app.key", key.encode(), new=True)
    state.update(vds=args.vds or "local", signer=key.verify_key.encode().hex())
    emit(index, state, mode=0o600, new=True)
    proof = agent(state, "prepare", transfer=args.from_dotenv)
    node = proof["data"]["node"]
    info = sdk.verify(node, "own-node-v1", proof)
    need(
        info
        == dict(
            node=node, signer=state["signer"], id=home.name, expires=info["expires"]
        )
        and node != state["signer"]
        and re.fullmatch("[0-9a-f]{64}", node),
        "wrong_node",
    )
    state.update(node=node)
    emit(index, state, mode=0o600)
    packet = sdk.sign(key, "own-enroll-v1", dict(action="register", proof=proof))
    result = sdk.call(connect.BASE, "free", packet)
    config = result["config"]
    need(
        set(config) == {"url", "tenant", "project", "account", "node", "operation"}
        and config["node"] == node
        and re.fullmatch("user-[0-9]+", config["tenant"]),
        "wrong_route",
    )
    claim = dict(
        code=home.name,
        intent=dict(
            mode="own", node=node, model=plan["model"], max_tokens=args.max_tokens
        ),
    )
    ctx = connect.bind(sdk, home, claim, result)
    transfer = ""
    if args.from_dotenv:
        transfer = sdk.seal(
            node,
            dict(
                project=config["project"],
                account=config["account"],
                credentials={"api_key": value},
            ),
        ).hex()
    ready(
        state,
        ctx,
        dict(
            tenant=config["tenant"],
            model=plan["model"],
            max_calls=args.max_calls,
            max_tokens=args.max_tokens,
            transfer=transfer,
            **budget,
        ),
    )
    if args.probe:
        try:
            response = runtime.request(
                ctx,
                model=plan["model"],
                max_tokens=min(32, args.max_tokens),
                messages=[{"role": "user", "content": "Reply OK."}],
            )
            need(response.choices[0].message.content.strip(), "empty_response")
        except Exception:
            raise Review("probe_failed_check_provider_before_retry") from None

    def confirm():
        if args.from_dotenv:
            need(
                source_identity(source) == identity
                and read(source, private=True) == before,
                "credential_changed",
            )
            if args.move:
                app.switch([(source, before, clean, 0o600)])

    connect.activate(root, home, dict(key_name=FIELD), snapshot, confirm)
    return dict(
        state="connected",
        registered=True,
        provider="openai",
        node="verified",
        files=plan["files"],
        model_probe="passed" if args.probe else "not_requested",
        usd_budget=budget.get("usd_budget"),
        moved=args.move,
    )


def existing(home):
    connect.load(home)
    return runtime.context(home, home / "sdk")


def run(args):
    need(
        sys.flags.isolated and sys.dont_write_bytecode and sys.version_info >= (3, 12),
        "use_python_3_12_IB",
    )
    need(
        not any(
            os.environ.get(k) for k in ("GBK_APP_HOME", "GBK_SDK_DIR", "GBK_TRANSPORT")
        ),
        "existing_runtime_configuration",
    )
    root = Path.cwd().resolve()
    data = Path.home() / ".gatebykey"
    need(
        not data.is_relative_to(root) and not root.is_relative_to(data),
        "separate_home_required",
    )
    directory = connect.private(connect.private(data) / "apps")
    index = data / ("own-" + hashlib.sha256(os.fsencode(root)).hexdigest() + ".json")
    marker = root / app.PACKAGE / "connection.id"
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if args.usd_budget is not None:
        need(args.action == "register" and not index.exists(), "usd_budget_requires_new_binding")
    if index.exists():
        state = json.loads(read(index, private=True))
        name = state["binding"]
        need(UUID(name).hex == name, "binding_id_invalid")
        home = directory / name
        runtime.bridge.protected(home, directory=True)
        ctx = existing(home) if (home / "binding.json").exists() else None
        if args.action == "revoke":
            remove(root, index, state, home, ctx)
            return dict(state="revoked", source_restored=False, owner_files_removed=False)
        need(
            ctx and read(marker) == name.encode(), "interrupted_setup_review_or_revoke"
        )
        need(
            (not args.vds or args.vds == state["vds"])
            and (not args.here or state["vds"] == "local"),
            "different_vds",
        )
        app.integrate(root, FIELD, check=True)
        ready(state, ctx)
        return dict(
            state="already_configured", node="verified", model_probe="not_requested"
        )
    need(
        args.action == "register" and not marker.exists() and not marker.is_symlink(),
        "check_existing_binding",
    )
    home = directory / uuid4().hex
    home.mkdir(mode=0o700)
    state = dict(binding=home.name)
    try:
        return register(args, root, index, home, state)
    except Exception:
        try:
            ctx = existing(home) if (home / "binding.json").exists() else None
            if index.exists():
                remove(root, index, state, home, ctx)
            else:
                connect.cleanup(home)
        except Exception:
            raise Review("cleanup_unconfirmed_use_revoke") from None
        raise


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("register", "check", "revoke"))
    location = p.add_mutually_exclusive_group()
    location.add_argument(
        "--vds", help="Previously verified OpenSSH alias for the user VDS"
    )
    location.add_argument(
        "--here", action="store_true", help="This application host is the user VDS"
    )
    p.add_argument("--from-dotenv", action="store_true")
    p.add_argument("--probe", action="store_true")
    p.add_argument("--move", action="store_true")
    p.add_argument("--max-tokens", type=int, default=1024)
    p.add_argument("--max-calls", type=int, default=1000)
    p.add_argument("--usd-budget", type=Path, help="Local USD caps and model rates JSON for a new binding")
    try:
        result = run(p.parse_args())
    except Review as e:
        result = dict(state="review_required", reason=str(e))
    except Exception:
        result = dict(
            state="review_required", reason="check_node_ssh_relay_and_private_files"
        )
    print(json.dumps(result))
    return 2 if result["state"] == "review_required" else 0


if __name__ == "__main__":
    sys.exit(main())
