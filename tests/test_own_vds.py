"""Only synthetic local inputs. These tests never register, start units or call a provider."""

from io import BytesIO
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from uuid import uuid4
import time
import json

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import free
import vds_agent

APP = """from openai import OpenAI
chat = OpenAI()
reply = chat.chat.completions.create(model="sample", messages=[], max_tokens=8)
"""


class RegistrationBoundaries(unittest.TestCase):
    def test_usd_budget_installed_and_verified_without_registration(self):
        from gate_connector import node, secure, selfhost
        from gate_connector.provider_catalog import check_box
        self.addCleanup(os.umask, os.umask(0o077))
        with (tempfile.TemporaryDirectory() as tmp,
              patch.object(Path, "home", return_value=Path(tmp).resolve()),
              patch.object(vds_agent, "service"),
              patch.object(vds_agent, "__loader__", SimpleNamespace(archive=Path(tmp) / "bundle")),
              patch.object(vds_agent, "secret_file", return_value="sk-test-" + "x" * 25)):
            path = Path(tmp).resolve() / "limits.json"
            options = dict(usd_budget=dict(per_24h="2.50"),
                           usd_rates=dict(sample=dict(input_per_million="1", output_per_million="5")))
            path.write_text(json.dumps(options))
            with self.assertRaises(free.Review):
                free.budget_options(path, "missing")
            fields = free.budget_options(path, "sample")
            self.assertEqual(fields, options)
            (Path(tmp) / "bundle").write_bytes(free.archive())
            ident, account = uuid4().hex, str(uuid4())
            root = Path.home() / ".gatebykey/nodes" / ident
            root.mkdir(mode=0o700, parents=True)
            key = node.SigningKey.generate()
            signer = vds_agent.public(node.SigningKey.generate())
            node.write(root / "node.key", key.encode())
            node.write(root / "signer", signer.encode())
            (root / "runtime").mkdir(mode=0o700)
            node.initialize(root / "runtime/journal.db")
            data = dict(id=ident, signer=signer, node=vds_agent.public(key), action="install",
                        account=account, project=str(uuid4()), tenant="user-1", model="sample",
                        max_tokens=8, max_calls=20, transfer="", nonce=uuid4().hex, **fields)
            proof = vds_agent.run(data)
            self.assertEqual(secure.verify(data["node"], "own-ready-v1", proof)["account"], account)
            profile = node.base_config(root)["accounts"][account]
            self.assertEqual(profile["usd_budget"], fields["usd_budget"])
            box = secure.open_credentials(key, (root / (account + ".box")).read_bytes())
            check_box(profile, box)
            with self.assertRaises(ValueError):
                check_box(dict(profile, usd_budget=dict(per_24h="500")), box)
            with (patch.object(sys, "argv", ["selfhost", "--home", str(root), "budget", account]),
                  redirect_stdout(StringIO()) as output):
                selfhost.main()
            self.assertEqual(json.loads(output.getvalue()),
                             {"per_24h": {"limit": "2.500000", "remaining": "2.500000"}})

    def test_bootstrap_runs_the_transferred_zip_outside_the_checkout(self):
        # Use the actual SSH bootstrap protocol and a new HOME. Discarding an
        # absent binding is a successful local action without systemd or HTTP.
        bundle = free.archive()
        request = json.dumps(dict(action="discard", id=uuid4().hex, signer="a" * 64)).encode()
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, "-IB", "-c", free.BOOT],
                input=str(len(bundle)).encode() + b"\n" + bundle + request,
                cwd=tmp, env={"HOME": tmp, "PATH": os.defpath},
                capture_output=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertEqual(json.loads(result.stdout), {"removed": True})
            self.assertEqual(list((Path(tmp) / ".gatebykey/nodes").iterdir()), [])

    def test_only_approved_files_travel_to_node(self):
        with ZipFile(BytesIO(free.archive())) as bundle:
            self.assertLess(len(bundle.namelist()), 20)
            self.assertIn("__main__.py", bundle.namelist())
            self.assertIn("gate_connector/executor.py", bundle.namelist())
            for name in bundle.namelist():
                self.assertTrue(name.endswith(".py"))
                self.assertNotIn("..", name)
                self.assertTrue(
                    name == "__main__.py" or name.startswith("gate_connector/")
                )
        self.assertEqual(vds_agent.ORIGIN, "https://api.openai.com")
        self.assertEqual(vds_agent.RELAY, free.connect.BASE)

    def test_verified_ssh_only(self):
        state = dict(binding="a" * 32, signer="b" * 64)
        with patch.object(free.subprocess, "run") as run:
            for host in (
                "-oProxyCommand=x",
                "node extra",
                "ssh://example.org",
                "node\n",
            ):
                with self.assertRaises(free.Review):
                    free.agent(dict(state, vds=host), "prepare")
            run.assert_not_called()
            run.return_value = SimpleNamespace(returncode=0, stdout=b"{}")
            free.agent(dict(state, vds="vds"), "install", transfer="opaque-fixture")
            argv = run.call_args.args[0]
            self.assertIn("StrictHostKeyChecking=yes", argv)
            self.assertIn("BatchMode=yes", argv)
            self.assertNotIn("opaque-fixture", " ".join(argv))
            self.assertIn(b"opaque-fixture", run.call_args.kwargs["input"])

    def test_key_source_is_local_and_private(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(Path, "home", return_value=Path(tmp)),
        ):
            parent = Path(tmp) / ".gatebykey/import"
            parent.mkdir(mode=0o700, parents=True)
            file = parent / "openai.key"
            key = "sk-test-" + "x" * 25
            file.write_text(key)
            file.chmod(0o644)
            with self.assertRaises(ValueError):
                vds_agent.secret_file()
            file.chmod(0o600)
            self.assertEqual(vds_agent.secret_file(), key)
            vds_agent.validate(key)
            for bad in [
                "sk-keyguard-" + "a" * 30,
                "sk-ant-" + "a" * 30,
                "",
                key + "\n",
            ]:
                with self.assertRaises(ValueError):
                    vds_agent.validate(bad)

    @unittest.skipUnless(sys.version_info >= (3, 12), "Python 3.12+")
    def test_migration_must_be_explicit_and_probe_authorized(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, {}, clear=True),
            patch.object(free.connect, "load") as sdk,
        ):
            root = Path(tmp).resolve()
            (root / "app.py").write_text(APP)
            secret = root / ".env"
            raw = b"OPENAI_API_KEY=sk-keyguard-live-synthetic0123456789\n"
            secret.write_bytes(raw)
            secret.chmod(0o600)
            for move, probe, source in [
                (True, False, True),
                (False, True, True),
                (True, True, False),
                (True, True, True),
            ]:
                args = SimpleNamespace(
                    vds="my-vds",
                    here=False,
                    move=move,
                    probe=probe,
                    from_dotenv=source,
                    max_tokens=8,
                    max_calls=2,
                )
                with self.assertRaises(free.Review):
                    free.register(args, root, None, None, {})
            sdk.assert_not_called()
            self.assertEqual(secret.read_bytes(), raw)
            self.assertEqual((root / "app.py").read_text(), APP)

    def test_connect_checks_original_signed_start_before_binding(self):
        from gate_connector import secure

        for mode in ("studio", "rented"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                home = Path(tmp).resolve()
                key = vds_agent.node.SigningKey.generate()
                node = vds_agent.public(vds_agent.node.SigningKey.generate())
                intent = dict(signer=vds_agent.public(key), node=node if mode == "studio" else "",
                              mode=mode, model="demo", max_tokens=8, max_calls=5)
                start = secure.sign(key, "connect-app-v1", dict(intent, action="start", counter=time.time_ns()))
                code = secure.digest(start)[:12].upper()
                config = dict(node=node, url=free.connect.BASE, operation="chat", tenant="sample",
                              project=str(uuid4()), account=str(uuid4()))
                if mode == "rented":
                    config["lease"] = str(uuid4())
                sdk = SimpleNamespace(verify=secure.verify, digest=secure.digest, private=lambda _: key,
                                      managed_identity=lambda _: node, decode=json.loads)
                box = secure.seal(intent["signer"], dict(code=code, account=config["account"], token=uuid4().hex))
                reply = dict(state="claimed", config=config, box=box.hex())
                state = dict(code=code, start=start, intent=intent)
                for change in (dict(code="INVALID"), dict(intent=dict(intent, max_calls=99))):
                    with self.assertRaises(free.Review):
                        free.connect.bind(sdk, home, dict(state, **change), reply)
                self.assertFalse((home / "binding.json").exists())
                (home / "app.key").touch(mode=0o600)
                with patch.object(free.runtime.bridge, "load_sdk", return_value=sdk):
                    _, (bound, _, _, policy) = free.connect.bind(sdk, home, state, reply)
                self.assertEqual(bound, config)
                self.assertEqual(policy["node"], node)

    def test_lost_prepare_response_can_only_discard_matching_uninstalled_node(self):
        self.addCleanup(os.umask, os.umask(0o077))
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path, "home", return_value=Path(tmp).resolve()):
            data = dict(id=uuid4().hex, action="discard", signer="ab" * 32, node=None)
            root = Path(tmp) / ".gatebykey/nodes" / data["id"]
            root.mkdir(mode=0o700, parents=True)
            root.parent.chmod(0o700)
            root.parent.parent.chmod(0o700)
            (root / "signer").write_text(data["signer"])
            vds_agent.node.write(root / "node.key", vds_agent.node.SigningKey.generate().encode())
            (root / "runtime").mkdir(mode=0o700)
            vds_agent.node.initialize(root / "runtime/journal.db")
            with self.assertRaises(ValueError):
                vds_agent.run(dict(data, signer="cd" * 32))
            (root / "node.json").write_text("{}")
            with self.assertRaises(ValueError):
                vds_agent.run(data)
            (root / "node.json").unlink()
            self.assertEqual(vds_agent.run(data), {"removed": True})
            self.assertFalse(root.exists())
            self.assertEqual(vds_agent.run(data), {"removed": True})

    def test_revocation_failure_keeps_retry_state(self):
        with (
            patch.object(free, "control", return_value="revoked"),
            patch.object(free, "agent", side_effect=free.Review("offline")),
            patch.object(free.connect, "cleanup") as cleanup,
        ):
            with self.assertRaises(free.Review):
                free.remove(None, None, {"node": "a" * 64}, None, object())
            cleanup.assert_not_called()
