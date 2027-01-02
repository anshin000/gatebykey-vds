"""Synthetic grants, separate signing keys, disposable SQLite and no network."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr
import io
import json
import sqlite3
import threading
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

import test_controls
from gate_connector import ledger, node, secure, usd
from gate_connector.local_policy import check_profile


class KeyBudget(unittest.TestCase):
    def setUp(self):
        self.out = self.enterContext(redirect_stderr(io.StringIO()))
        t = self.t = test_controls.Controls()
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.addCleanup(t.tearDown)
        # 11 microdollars reserved, 2 metered for a completed synthetic call.
        self.rates = {"fixture": dict(input_per_million="0.001", output_per_million="1")}
        t.send.return_value = dict(text="answer", usage=dict(prompt_tokens=3, completion_tokens=1))
        self.db = self.enterContext(closing(sqlite3.connect(t.cfg["state"])))

    def grant(self, *, account=None, key=None, **limits):
        t = self.t
        account, key = account or t.account, key or t.signer
        profile = dict(t.policy, max_calls=20, signer=key.verify_key.encode().hex(),
                       usd_budget=limits, usd_rates=self.rates)
        (t.home / (account + ".policy.json")).write_bytes(secure.encode(profile))
        if account != t.account:
            (t.home / (account + ".box")).write_bytes(secure.seal(t.public, dict(
                account=account, project=t.route["project"], credentials={"api_key": t.credential})))
        return profile

    def deliver(self, packet=None):
        t = self.t
        reply = node.deliver(packet or t.fixture(), node.base_config(t.home), t.node_key)
        return secure.verify(t.public, "reply", reply)["result"]["status"]

    def holds(self):
        if not self.db.execute("SELECT 1 FROM sqlite_master WHERE name='usd_spend'").fetchone():
            return []
        return self.db.execute("SELECT held,metered FROM usd_spend ORDER BY rowid").fetchall()

    def denial(self, reason):
        self.assertEqual(json.loads(self.out.getvalue().splitlines()[-1]),
                         dict(event="request_rejected", reason=reason))

    def test_exact_cap_settlement_and_cached_reply(self):
        profile = self.grant(per_request="0.000011", total="0.000013")
        accounts = {self.t.account: profile}
        self.assertEqual(usd.report(self.db, profile, accounts)["total"]["remaining"], "0.000013")
        packet = self.t.fixture()
        self.assertEqual(self.deliver(packet), "completed")
        self.assertEqual(self.deliver(packet), "completed")
        self.assertEqual(self.holds(), [(11, 2)])
        self.assertEqual(self.deliver(), "completed")
        self.assertEqual(self.deliver(), "quota_exhausted")
        self.denial("usd_total")
        self.assertEqual(self.holds(), [(11, 2)] * 2)
        self.assertEqual(usd.report(self.db, profile, accounts)["total"]["remaining"], "0.000009")
        self.assertEqual(self.t.send.call_count, 2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM attempts").fetchone(), (2,))
        ledger.compatible(self.db)

    def test_per_request_denial_before_dispatch_and_rounding(self):
        self.grant(per_request="0.000010")
        self.assertEqual(self.deliver(), "quota_exhausted")
        self.denial("usd_per_request")
        self.assertEqual(self.holds(), [])
        self.t.send.assert_not_called()
        self.assertEqual(self.deliver(self.t.fixture(max_tokens=7)), "completed")
        self.assertEqual(self.holds(), [(10, 2)])
        self.assertEqual(usd.chat_cost(self.rates["fixture"], 1, 0), 1)

    def test_reported_overrun_counts_and_invalid_usage_keeps_hold(self):
        self.grant(total="0.000030")
        self.t.send.return_value["usage"]["completion_tokens"] = 19
        self.assertEqual(self.deliver(), "completed")
        self.assertEqual(json.loads(self.out.getvalue()), dict(event="usd_estimate_exceeded"))
        self.assertEqual(self.holds(), [(11, 20)])
        self.assertEqual(self.deliver(), "quota_exhausted")
        self.denial("usd_total")
        self.t.send.return_value["usage"]["prompt_tokens"] = False
        self.assertEqual(self.deliver(self.t.fixture(max_tokens=7)), "unknown")
        self.assertEqual(self.holds(), [(11, 20), (10, None)])

    def test_existing_unpriced_attempt_is_not_free(self):
        self.assertEqual(self.deliver(), "completed")
        self.grant(total="10")
        self.assertEqual(self.deliver(), "quota_exhausted")
        self.denial("usd_history")
        self.t.send.assert_called_once()

    def test_same_key_shares_across_accounts_other_key_independent(self):
        self.grant(total="0.000011")
        shared, separate = str(uuid4()), str(uuid4())
        key = node.SigningKey.generate()
        self.grant(account=shared, total="0.000011")
        self.grant(account=separate, key=key, total="0.000012")
        self.assertEqual(self.deliver(), "completed")
        with patch.object(self.t, "account", shared):
            self.assertEqual(self.deliver(), "quota_exhausted")
            self.denial("usd_total")
        with patch.object(self.t, "account", separate), patch.object(self.t, "signer", key):
            self.assertEqual(self.deliver(), "completed")
            self.assertEqual(self.deliver(), "quota_exhausted")
        self.assertEqual(self.t.send.call_count, 2)
        self.assertEqual(self.db.execute("SELECT count(DISTINCT owner) FROM usd_spend").fetchone(), (2,))

    def test_two_requests_for_last_dollars(self):
        self.grant(total="0.000011")
        entered, release = threading.Event(), threading.Event()

        def wait_for_provider(*args):
            entered.set()
            self.assertTrue(release.wait(15))
            return self.t.send.return_value

        self.t.send.side_effect = wait_for_provider
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.deliver)
            try:
                self.assertTrue(entered.wait(10))
                self.assertEqual(pool.submit(self.deliver).result(5), "quota_exhausted")
                self.denial("usd_total")
                self.assertEqual(self.holds(), [(11, None)])
            finally:
                release.set()
            self.assertEqual(first.result(10), "completed")
        self.t.send.assert_called_once()
        self.assertEqual(self.holds(), [(11, 2)])

    def test_rolling_limits_timeout_and_clock_rollback(self):
        self.grant(per_24h="0.000011", per_30d="0.000022")
        self.t.send.side_effect = TimeoutError(self.t.credential)
        start = int(time.time())
        for offset, reason in [(0, None), (-1, "usd_history"), (usd.DAY - 1, "usd_per_24h"),
                               (usd.DAY, None), (2 * usd.DAY, "usd_per_30d"), (30 * usd.DAY, None)]:
            with self.subTest(offset=offset), patch("time.time", return_value=start + offset):
                self.assertEqual(self.deliver(), "quota_exhausted" if reason else "unknown")
                if reason:
                    self.denial(reason)
        self.assertEqual(self.holds(), [(11, None)] * 3)
        self.assertEqual(self.t.send.call_count, 3)
        self.assertNotIn(self.t.credential, self.out.getvalue())

    def test_incomplete_history_and_failed_commit_do_not_restore_credit(self):
        self.grant(total="0.000013")
        with patch.object(node, "seal", side_effect=OSError()):
            with self.assertRaises(OSError):
                self.deliver()
        self.assertEqual(self.holds(), [(11, 2)])
        self.assertEqual(self.deliver(), "quota_exhausted")
        self.denial("usd_total")
        with self.db:
            self.db.execute("DELETE FROM usd_spend")
        self.assertEqual(self.deliver(), "quota_exhausted")
        self.denial("usd_history")
        self.t.send.assert_called_once()

    def test_failure_after_hold_insert_rolls_back_both_ledgers(self):
        self.grant(total="0.000011")
        self.db.execute("""CREATE TRIGGER abort_attempt BEFORE INSERT ON attempts
                           BEGIN SELECT RAISE(ABORT,'synthetic'); END""")
        self.assertEqual(self.deliver(), "unavailable")
        self.denial("journal_unavailable")
        self.t.send.assert_not_called()
        self.db.execute("DROP TRIGGER abort_attempt")
        self.assertEqual(self.deliver(), "completed")
        self.assertEqual(self.holds(), [(11, 2)])

    def test_unpriced_or_inconsistent_grants_fail_closed(self):
        profile = self.grant(total="1")
        check_profile(profile)
        for value in (0, 1, 0.1, True, "", "0", "-2", "0.0000001", "1e2", "NaN", "1."):
            with self.subTest(value=value), self.assertRaises(ValueError):
                check_profile(dict(profile, usd_budget=dict(total=value)))
        for change in (dict(usd_rates={}), dict(usd_budget={}), dict(usd_budget={"typo": "2"}),
                       dict(vision_models=["fixture"]), dict(usd_rates={"fixture": {}})):
            with self.assertRaises(ValueError):
                check_profile(dict(profile, **change))
        self.grant(account=str(uuid4()), total="2")
        with self.assertRaises(ValueError):
            node.base_config(self.t.home)
        with self.assertRaises(ValueError):
            usd.consistent([profile, self.t.policy])
        self.t.send.assert_not_called()
