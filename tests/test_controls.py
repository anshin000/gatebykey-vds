"""Self-contained policy and delivery fixtures. No project, provider or private SDK needed."""
import base64
import json
import sqlite3
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from gate_connector import executor, node, secure
from gate_connector.local_policy import check_profile
from system.network import render


class Controls(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = self.home = Path(tmp.name)
        self.node_key = node.SigningKey.generate()
        self.public = self.node_key.verify_key.encode().hex()
        self.signer = node.SigningKey.generate()
        self.route = dict(tenant="demo", project=str(uuid4()), node=self.public, url="https://gatebykey.com")
        self.account = str(uuid4())
        self.policy = dict(operation="chat", origin="https://api.openai.com", models=["fixture"],
                           max_calls=1, max_tokens=16, signer=self.signer.verify_key.encode().hex())
        (home / "runtime").mkdir(mode=0o700)
        executor.initialize(home / "runtime/journal.db")
        (home / "node.json").write_bytes(secure.encode(self.route))
        (home / (self.account + ".policy.json")).write_bytes(secure.encode(self.policy))
        self.credential = uuid4().hex
        (home / (self.account + ".box")).write_bytes(secure.seal(self.public, dict(
            account=self.account, project=self.route["project"], credentials={"api_key": self.credential})))
        self.cfg = node.base_config(home)
        self.send = self.enterContext(patch.object(executor, "_send", return_value={"text": "fake-answer"}))
        self.network = self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("Offline only")))

    def tearDown(self):
        self.network.assert_not_called()

    def fixture(self, model="fixture", max_tokens=8):
        route = dict(self.route, account=self.account, operation="chat", id=uuid4().hex,
                     expires_at=int(time.time()) + 60)
        del route["url"]
        chat = dict(model=model, messages=[dict(role="user", content="fake-question")], max_tokens=max_tokens)
        box = secure.sealed_field(self.public, "request", {"route": route, "input": chat})
        intent = dict(route, input={"sealed": box})
        return dict(approval=secure.sign(self.signer, "intent", intent), job=secure.chat_job(intent))

    def _private_box(self):
        path = self.home / (self.account + ".box")
        path.chmod(0o600)
        key = self.home / "node.key"
        key.write_bytes(self.node_key.encode())
        key.chmod(0o600)
        return path

    def test_optional_transit_outer_layer(self):
        from gate_connector import openbao
        path = self._private_box()
        original = path.read_bytes()
        encoded = base64.b64encode(original).decode()
        def fixture(account, operation, body):
            self.assertEqual(account, self.account)
            if operation == "encrypt":
                self.assertEqual(body, {"plaintext": encoded})
                return {"ciphertext": "vault:v1:ZmFrZQ=="}
            self.assertEqual((operation, body), ("decrypt", {"ciphertext": "vault:v1:ZmFrZQ=="}))
            return {"plaintext": encoded}

        with patch.object(openbao, "_request", side_effect=fixture) as calls:
            openbao.manage(self.home, self.account, protect=True)
            after = path.read_bytes()
            self.assertTrue(after.startswith(openbao.PREFIX))
            self.assertNotIn(original, after)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            openbao.manage(self.home, self.account, protect=True)
            self.assertEqual(path.read_bytes(), after)
            calls.reset_mock()
            denied = node.deliver(self.fixture("other"), self.cfg, self.node_key)
            self.assertEqual(denied["data"]["result"]["status"], "denied")
            calls.assert_not_called()
            packet = self.fixture()
            reply = node.deliver(packet, self.cfg, self.node_key)
            self.assertEqual(reply["data"]["result"]["status"], "completed")
            self.assertEqual(node.deliver(packet, self.cfg, self.node_key), reply)
            calls.assert_called_once()
            self.send.assert_called_once()

    def test_transit_roundtrip_required_before_replace(self):
        from gate_connector import openbao
        path = self._private_box()
        original = path.read_bytes()
        replies = [{"ciphertext": "vault:v1:ZmFrZQ=="}, {"plaintext": base64.b64encode(b"x"*70).decode()}]
        with patch.object(openbao, "_request", side_effect=replies), self.assertRaises(ValueError):
            openbao.manage(self.home, self.account, protect=True)
        self.assertEqual(path.read_bytes(), original)

    def test_unavailable_transit_never_reaches_provider(self):
        from gate_connector import openbao
        path = self._private_box()
        path.write_bytes(openbao.PREFIX + b"vault:v1:ZmFrZQ==")
        with patch.object(openbao, "_request", side_effect=TimeoutError()):
            result = node.deliver(self.fixture(), self.cfg, self.node_key)
        self.assertNotEqual(result["data"]["result"]["status"], "completed")
        self.send.assert_not_called()
        self.assertNotIn(self.credential, repr(result))

    def test_delivery_quota_and_replay(self):
        packet = self.fixture()
        result = node.deliver(packet, self.cfg, self.node_key)
        self.assertEqual(secure.verify(self.public, "reply", result)["result"]["status"], "completed")
        for value in (self.credential, "fake-question", "fake-answer"):
            self.assertNotIn(value, json.dumps([packet, result]))
        self.assertEqual(node.deliver(packet, self.cfg, self.node_key), result)
        again = node.deliver(self.fixture(), self.cfg, self.node_key)
        self.assertEqual(again["data"]["result"]["status"], "quota_exhausted")
        self.send.assert_called_once()

    def test_two_requests_for_last_slot(self):
        """A competing request must lose the slot before the provider replies."""
        packets = [self.fixture(), self.fixture()]
        self.assertNotEqual(packets[0]["job"]["id"], packets[1]["job"]["id"])
        start = threading.Barrier(3)  # two workers and the test thread
        entered = threading.Event()
        release = threading.Event()

        def dispatch(*args):
            entered.set()
            if not release.wait(timeout=15):
                raise AssertionError("Mock provider was never released")
            return {"text": "fake-answer"}

        def submit(packet):
            start.wait(timeout=10)
            reply = node.deliver(packet, self.cfg, self.node_key)
            return secure.verify(self.public, "reply", reply)["result"]["status"]

        def reservations():
            with closing(sqlite3.connect(self.cfg["state"])) as db:
                return db.execute("SELECT id, status FROM attempts").fetchall()

        self.send.side_effect = dispatch
        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = {pool.submit(submit, p): p["job"]["id"] for p in packets}
            try:
                start.wait(timeout=10)
                self.assertTrue(entered.wait(timeout=10), "Neither request reached the mock")
                done, pending = wait(ids, timeout=5, return_when=FIRST_COMPLETED)
                self.assertEqual(len(done), 1, "Expected one decision while the mock was paused")
                rejected, = done
                winner, = pending
                self.assertEqual(rejected.result(), "quota_exhausted")
                self.assertEqual(reservations(), [(ids[winner], "unknown")])
            finally:
                release.set()
            self.assertEqual(winner.result(timeout=10), "completed")

        self.send.assert_called_once()
        self.assertEqual(reservations(), [(ids[winner], "completed")])

    def test_exact_token_limit_is_allowed(self):
        reply = node.deliver(self.fixture(max_tokens=16), self.cfg, self.node_key)
        self.assertEqual(reply["data"]["result"]["status"], "completed")
        self.send.assert_called_once()

    def test_excess_tokens_do_not_consume_call_allowance(self):
        denied = node.deliver(self.fixture(max_tokens=17), self.cfg, self.node_key)
        self.assertEqual(denied["data"]["result"], {"status": "denied"})
        self.send.assert_not_called()

        allowed = node.deliver(self.fixture(max_tokens=16), self.cfg, self.node_key)
        self.assertEqual(allowed["data"]["result"]["status"], "completed")
        self.send.assert_called_once()

    def test_revocation_after_poll_blocks_cache_and_new_requests(self):
        packet = self.fixture()
        node.deliver(packet, self.cfg, self.node_key)
        path = self.home / (self.account + ".policy.json")
        path.unlink()
        for request in (packet, self.fixture()):
            reply = node.deliver(request, self.cfg, self.node_key)
            self.assertEqual(reply["data"]["result"], {"status": "denied"})
        path.write_bytes(secure.encode(dict(self.policy, max_calls=2)))
        self.assertEqual(node.deliver(packet, self.cfg, self.node_key)["data"]["result"], {"status": "denied"})
        path.write_bytes(secure.encode(self.policy))
        (self.home / (self.account + ".box")).unlink()
        self.assertEqual(node.deliver(packet, self.cfg, self.node_key)["data"]["result"], {"status": "denied"})
        self.send.assert_called_once()

    def test_failed_reply_insert_rolls_back_completion_without_retry(self):
        packet = self.fixture()
        with closing(sqlite3.connect(self.cfg["state"])) as db:
            db.execute("CREATE TABLE replies (fingerprint TEXT PRIMARY KEY, expires INTEGER, sealed BLOB)")
            db.execute("""CREATE TRIGGER reject_cache BEFORE INSERT ON replies
                          BEGIN SELECT RAISE(ABORT,'storage unavailable'); END""")
            with self.assertRaises(sqlite3.IntegrityError):
                node.deliver(packet, self.cfg, self.node_key)
            self.assertEqual(db.execute("SELECT status FROM attempts").fetchall(), [("unknown",)])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM replies").fetchone(), (0,))
        again = node.deliver(packet, self.cfg, self.node_key)
        self.assertEqual(again["data"]["result"], {"status": "duplicate_unknown"})
        self.send.assert_called_once()

    def test_policy_denial(self):
        reply = node.deliver(self.fixture("not-approved"), self.cfg, self.node_key)
        self.assertEqual(reply["data"]["result"], {"status": "denied"})
        self.send.assert_not_called()

    def test_local_policy_schema(self):
        for setting in ({"models": "fixture"}, {"models": []}, {"max_calls": True}, {"max_tokens": 0},
                        {"origin": "http://example.com"}, {"origin": "https://example.com:8443"}):
            with self.subTest(setting=setting), self.assertRaises(ValueError):
                check_profile({**self.policy, **setting})

    def test_checkout_configuration(self):
        example = Path(__file__).resolve().parents[1] / "gate_connector/stripe.example.json"
        policy = dict(json.loads(example.read_text()), signer=self.policy["signer"])
        check_profile(policy)
        for setting in ({"max_amount_minor": 0}, {"currencies": "EUR"}, {"origin": "https://example.com"},
                        {"checkout_origin": "https://example.com"}, {"cancel_url": "http://shop.example"},
                        {"checkout_origin": "https://checkout.stripe.com:443"}):
            with self.subTest(setting=setting), self.assertRaises(ValueError):
                check_profile({**policy, **setting})

    def test_separate_account_allowances_on_one_node(self):
        other = str(uuid4())
        signer = node.SigningKey.generate()
        credential = uuid4().hex
        policy = dict(self.policy, signer=signer.verify_key.encode().hex())
        (self.home / (other + ".policy.json")).write_bytes(secure.encode(policy))
        (self.home / (other + ".box")).write_bytes(secure.seal(self.public, dict(
            account=other, project=self.route["project"], credentials={"api_key": credential})))
        cfg = node.base_config(self.home)

        def status(account, key):
            with patch.object(self, "account", account), patch.object(self, "signer", key):
                packet = self.fixture()
            reply = node.deliver(packet, cfg, self.node_key)
            return secure.verify(self.public, "reply", reply)["result"]["status"]

        self.assertEqual(status(self.account, self.signer), "completed")
        self.assertEqual(status(self.account, self.signer), "quota_exhausted")
        self.assertEqual(status(other, self.signer), "denied")
        self.send.assert_called_once()
        self.assertEqual(status(other, signer), "completed")
        self.assertEqual([call.args[3]["api_key"] for call in self.send.call_args_list],
                         [self.credential, credential])

        # Each delivery opens the same on-disk journal with a fresh request ID.
        cfg = node.base_config(self.home)
        self.assertEqual(status(self.account, self.signer), "quota_exhausted")
        self.assertEqual(status(other, signer), "quota_exhausted")
        self.assertEqual(self.send.call_count, 2)

    def test_network_destinations(self):
        pins = dict(dns=["192.0.2.1"], https=["192.0.2.2", "2001:db8::1"])
        rules = render(pins)
        self.assertIn("ip daddr { 192.0.2.2 } tcp dport 443", rules)
        self.assertIn("ip6 daddr { 2001:db8::1 } tcp dport 443", rules)
        for item in ([], ["*"], ["192.0.2.0/24"], ["localhost"], ["::1"]):
            with self.subTest(item=item), self.assertRaises(ValueError):
                render(dict(pins, https=item))
