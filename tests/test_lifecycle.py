"""Cross-version journal, application receipts, retries and network approval."""
import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from nacl.signing import SigningKey

from gate_connector import executor, ledger, node, secure, selfhost
from gate_connector.local_policy import check_profile


class Lifecycle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        (self.home / "runtime").mkdir()
        self.db = self.home / "runtime/journal.db"
        executor.initialize(self.db)
        self.job = dict(account=str(uuid4()), id="order1", operation="stripe.checkout")
        self.order = dict(amount_minor=1990, currency="EUR")
        self.project = str(uuid4())
        self.signer = SigningKey.generate()
        self.public = self.signer.verify_key.encode().hex()

    def reserve(self, **changes):
        with closing(sqlite3.connect(self.db)) as db:
            return executor._reserve(db, {**self.job, **changes}, 1, self.order)

    def receipt(self, **changes):
        data = dict(self.job, **self.order, project=self.project,
                    outcome="confirmed", evidence_sha256="ab" * 32)
        ledger.automatic(self.db, self.project, self.job["account"], self.public,
                         secure.sign(self.signer, "reconciliation", {**data, **changes}))

    def test_concurrent_attempts_and_independent_orders(self):
        from concurrent.futures import ThreadPoolExecutor

        def reserve(ref):
            with closing(sqlite3.connect(self.db)) as db:
                return executor._reserve(db, dict(self.job, id=ref), 10, self.order, {"EUR": 3980})

        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(reserve, ["order1"] * 4))
        self.assertCountEqual(outcomes, [None] + ["duplicate_unknown"] * 3)
        self.assertIsNone(reserve("order2"))
        self.receipt(outcome="not-created")
        self.assertEqual(reserve("order3"), "quota_exhausted")

    def test_restoring_requires_resolved_payments_and_legacy_rows(self):
        self.reserve()
        with closing(sqlite3.connect(self.db)) as db:
            with self.assertRaises(ValueError):
                ledger.require_reconciled(db)
            self.receipt()
            ledger.require_reconciled(db)
            with db:
                db.execute("INSERT INTO attempts VALUES ('chat','d','x','unknown')")
                db.execute("INSERT INTO operations VALUES ('chat',1,'chat',NULL,NULL)")
            ledger.require_reconciled(db)
            with db:
                db.execute("DROP TABLE operations")
                db.execute("DROP TABLE resolutions")
            with self.assertRaises(ValueError):
                ledger.require_reconciled(db)

    def test_matching_order_cannot_reconcile_another_account(self):
        self.reserve()
        account = str(uuid4())
        receipt = secure.sign(self.signer, "reconciliation", dict(
            self.job, **self.order, account=account, project=self.project,
            outcome="confirmed", evidence_sha256="ab" * 32))
        with self.assertRaises(ValueError):
            ledger.automatic(self.db, self.project, account, self.public, receipt)
        self.assertEqual(len(ledger.report(self.db)), 1)

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "POSIX receipt inbox")
    def test_inbox_rejects_links_and_oversize_without_overwriting(self):
        inbox = self.home / "runtime/receipts"
        inbox.mkdir()
        target = self.home / "untouched"
        target.write_text("unchanged")
        (inbox / "a.json").symlink_to(target)
        (inbox / "b.json").hardlink_to(target)
        (inbox / "c.json").write_bytes(b"x" * 8193)
        (inbox / "c.rejected").write_bytes(b"keep")
        with redirect_stderr(io.StringIO()):
            selfhost.process_inbox(self.home)
        self.assertEqual(target.read_text(), "unchanged")
        self.assertEqual(len(list(inbox.glob("*.rejected"))), 4)
        self.assertEqual((inbox / "c.rejected").read_bytes(), b"keep")

    def test_receipt_requires_same_order_and_never_resets_quota(self):
        self.assertIsNone(self.reserve())
        for fields in ({"amount_minor": 1}, {"account": str(uuid4())}, {"project": str(uuid4())},
                       {"currency": "USD"}, {"operation": "chat"}, {"id": "missing"}):
            with self.assertRaises(ValueError):
                self.receipt(**fields)
        self.assertEqual(len(ledger.report(self.db)), 1)
        self.receipt()
        self.receipt()
        with self.assertRaises(ValueError):
            self.receipt(outcome="not-created")
        self.assertFalse(ledger.report(self.db))
        self.assertEqual(ledger.report(self.db, True)[0]["outcome"], "confirmed")
        self.assertEqual(self.reserve(), "duplicate_unknown")
        self.assertEqual(self.reserve(id="order2"), "quota_exhausted")

    def test_old_journal_requires_manual_resolution(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO attempts VALUES ('order1','old',?,'unknown')", (self.job["account"],))
        self.assertIsNone(ledger.report(self.db)[0]["operation"])
        with self.assertRaises(ValueError):
            self.receipt()
        ledger.reconcile(self.db, self.job["account"], "order1", "not-created", b"verified")
        self.assertFalse(ledger.report(self.db))
        self.assertEqual(self.reserve(id="order2"), "quota_exhausted")

    def test_long_poll_only_backs_off_for_fast_empty_responses(self):
        sleeps = []
        with patch.object(node, "tick", side_effect=[False, False, True, ValueError()]) as tick, \
                patch.object(selfhost.time, "monotonic", side_effect=[0, .1, 4, 14, 15, 16]), \
                self.assertRaises(ValueError):
            selfhost.serve(self.home, sleep=sleeps.append)
        self.assertEqual(sleeps, [3])
        self.assertTrue(all(call.kwargs == {"wait": 10} for call in tick.call_args_list))

    def test_retry_backoff_only_for_transient_poll_errors(self):
        poll = Mock(side_effect=[TimeoutError("private")] * 8 +
                    [True, node.RelayFailure("relay_busy"), ValueError("configuration")])
        delays, out = [], io.StringIO()
        with redirect_stderr(out), self.assertRaises(ValueError):
            selfhost.serve(self.home, poll, delays.append)
        self.assertTrue(all(3 <= value <= 60 for value in delays))
        self.assertEqual(delays[-2], 60)
        self.assertLessEqual(delays[-1], 6)
        self.assertIn("relay_recovered", out.getvalue())
        self.assertNotIn("private", out.getvalue())

    def test_ready_clears_on_poll_loss_and_on_exit(self):
        marker = self.home / "runtime/ready"
        marker.touch()
        observed = []

        def poll(home):
            observed.append(marker.exists())
            if len(observed) == 1:
                return True
            if len(observed) == 2:
                raise node.RelayFailure("relay_busy")
            raise sqlite3.DatabaseError()

        with redirect_stderr(io.StringIO()), self.assertRaises(sqlite3.DatabaseError):
            selfhost.serve(self.home, poll, lambda _: None)
        self.assertEqual(observed, [False, True, False])
        self.assertFalse(marker.exists())

    def test_budget_counts_unknown_and_preserves_reservation_after_expiry(self):
        with closing(sqlite3.connect(self.db)) as db:
            def reserve(ref, expires=1):
                return executor._reserve(db, dict(self.job, id=ref, expires_at=expires),
                                         10, self.order, {"EUR": 3000})
            self.assertIsNone(reserve("order1"))
            self.assertEqual(reserve("order1", 999), "duplicate_unknown")
            self.assertEqual(reserve("order2"), "quota_exhausted")
            self.receipt(outcome="not-created")
            self.assertEqual(reserve("order2"), "quota_exhausted")

    def test_budgets_are_separate_for_each_currency(self):
        def reserve(ref, amount, currency):
            with closing(sqlite3.connect(self.db)) as db:
                return executor._reserve(db, dict(self.job, id=ref), 10,
                                         dict(amount_minor=amount, currency=currency),
                                         {"EUR": 2000, "USD": 1000})
        self.assertIsNone(reserve("eur-full", 2000, "EUR"))
        self.assertEqual(reserve("eur-over", 1, "EUR"), "quota_exhausted")
        self.assertIsNone(reserve("usd-full", 1000, "USD"))
        with closing(sqlite3.connect(self.db)) as db:
            attempts = db.execute("SELECT id FROM attempts ORDER BY id").fetchall()
            orders = db.execute("SELECT id, amount_minor, currency FROM operations ORDER BY id").fetchall()
        self.assertEqual(attempts, [("eur-full",), ("usd-full",)])
        self.assertEqual(orders, [("eur-full", 2000, "EUR"), ("usd-full", 1000, "USD")])

    def test_unavailable_and_unknown_have_distinct_events(self):
        from unittest.mock import patch
        raw = json.dumps(self.job)
        cfg = {"orders": {self.job["id"]: self.order}}
        out = io.StringIO()
        with patch.object(executor, "validate", return_value=({"max_calls": 5}, {})), \
                patch.object(executor, "_send", side_effect=TimeoutError("private")) as send, redirect_stderr(out):
            r = executor.execute(raw, cfg, self.db, credential_reader=Mock(side_effect=OSError()))
            self.assertEqual(r["status"], "unavailable")
            self.assertFalse(ledger.report(self.db))
            send.assert_not_called()
            r = executor.execute(raw, cfg, self.db, credential_reader=Mock(return_value={}))
            self.assertEqual(r["status"], "unknown")
            self.assertEqual(len(ledger.report(self.db)), 1)
            send.assert_called_once()
        self.assertIn("credential_unavailable", out.getvalue())
        self.assertIn("provider_result_unknown", out.getvalue())
        self.assertNotIn("private", out.getvalue())

    def test_beta_precision_and_callback(self):
        profile = json.loads((Path(executor.__file__).parent / "beta.example.json").read_text())
        profile.update(signer=self.public, origin="https://pay.example.com",
                       checkout_origin="https://checkout.example.com")
        check_profile(profile)
        profile.pop("max_total_minor")
        for changes in ({"currencies": ["JPY"]}, {"currencies": ["KWD"]}, {"callback_url": ""}):
            with self.assertRaises(ValueError):
                check_profile({**profile, **changes})

    @unittest.skipUnless(os.name == "posix", "Linux host utility")
    def test_dynamic_hosts_and_static_pins(self):
        from system.netcheck import resolve_plan
        cfg = {"dns": ["127.0.0.53"], "https": ["192.0.2.9"], "https_hosts": ["gatebykey.com"]}
        result = resolve_plan(cfg, {"gatebykey.com": ["1.1.1.1"]})
        self.assertIn(b"1.1.1.1", result)
        self.assertIn(b"192.0.2.9", result)
        for bad in ({"other": ["1.1.1.1"]}, {"gatebykey.com": []}, {"gatebykey.com": ["127.0.0.1"]}):
            with self.assertRaises(ValueError):
                resolve_plan(cfg, bad)

    def test_journal_compatibility_and_unknown_version(self):
        with closing(sqlite3.connect(self.db)) as db:
            ledger.compatible(db)
            ledger.tables(db)
            ledger.compatible(db)
            db.execute("PRAGMA user_version=1")
            with self.assertRaises(ValueError):
                ledger.compatible(db)
            db.execute("PRAGMA user_version=0")
            db.execute("ALTER TABLE operations RENAME COLUMN currency TO unexpected")
            with self.assertRaises(ValueError):
                ledger.compatible(db)

    def test_legacy_amount_cannot_be_invented_by_reconciliation(self):
        with closing(sqlite3.connect(self.db)) as db:
            with db:
                db.execute("INSERT INTO attempts VALUES ('prior','old',?,'unknown')", (self.job["account"],))
            for reconciled in (False, True):
                if reconciled:
                    ledger.reconcile(self.db, self.job["account"], "prior", "confirmed", b"proof")
                with redirect_stderr(io.StringIO()) as events:
                    self.assertEqual(executor._reserve(db, self.job, 10, self.order, {"EUR": 9000}),
                                     "quota_exhausted")
                self.assertIn("budget_missing_history", events.getvalue())
                self.assertEqual(db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 1)

    def test_lost_commit_after_provider_reply_stays_unknown(self):
        from unittest.mock import patch
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("CREATE TRIGGER loss BEFORE UPDATE ON attempts BEGIN SELECT RAISE(FAIL, 'test'); END")
        raw = json.dumps(self.job)
        cfg = {"orders": {self.job["id"]: self.order}}
        with patch.object(executor, "validate", return_value=({"max_calls": 5}, {})), \
                patch.object(executor, "_send", return_value={}) as send, redirect_stderr(io.StringIO()) as events:
            for status in ("unknown", "duplicate_unknown"):
                out = executor.execute(raw, cfg, self.db, credential_reader=Mock(return_value={}))
                self.assertEqual(out["status"], status)
            send.assert_called_once()
            self.assertIn("journal_commit_unknown", events.getvalue())
        self.assertEqual(ledger.report(self.db)[0]["amount_minor"], 1990)

    @unittest.skipUnless(os.name == "posix", "Linux host utility")
    def test_partial_network_save_restores_pair(self):
        from system import netcheck as network
        from unittest.mock import patch
        cfg = {"dns": ["127.0.0.53"], "https": ["192.0.2.9"]}
        old = network.resolve_plan(cfg, {})
        cached = json.dumps([cfg, {}], sort_keys=True).encode()
        with patch.object(network, "ETC", self.home):
            network.save("guard.nft", old)
            network.save("approved.json", cached)
            network.save("network.json", json.dumps(dict(cfg, https=["192.0.2.8"])).encode())
            original = network.save
            for point in (0, 1, 2):
                calls = []
                def fail(name, data):
                    calls.append(name)
                    if point == 0 and len(calls) == 1:
                        raise OSError()
                    original(name, data)
                    if len(calls) == point:
                        raise OSError()
                with patch.object(network, "save", fail), patch.object(network, "verify"), \
                        patch.object(network.subprocess, "check_output", return_value=b"{}"), \
                        patch.object(network.subprocess, "run", return_value=Mock(returncode=0)) as run, \
                        redirect_stderr(io.StringIO()) as events, self.assertRaises(OSError):
                    network.refresh(True)
                self.assertEqual(network.installed(), old)
                self.assertEqual((self.home / "guard.nft").read_bytes(), old)
                self.assertTrue(run.call_args.kwargs["input"].endswith(old))
                self.assertIn("GBK_NETWORK_ROLLED_BACK", events.getvalue())
