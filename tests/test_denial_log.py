"""Offline end-to-end checks for the VDS decision log. No relay or provider access."""
import io
import json
import sqlite3
import unittest
from contextlib import closing, redirect_stderr
from unittest.mock import patch

import test_controls
from gate_connector import diagnostics, executor, node, secure


class DenialLog(unittest.TestCase):
    def setUp(self):
        self.out = self.enterContext(redirect_stderr(io.StringIO()))
        self.t = test_controls.Controls()
        self.addCleanup(self.t.doCleanups)
        self.t.setUp()
        self.addCleanup(self.t.tearDown)

    def deliver(self, packet):
        reply = node.deliver(packet, self.t.cfg, self.t.node_key)
        return secure.verify(self.t.public, "reply", reply)["result"]["status"]

    def events(self, *expected):
        # Check the entire output, including unexpected fields or non-JSON lines.
        lines = self.out.getvalue().splitlines()
        self.assertEqual(lines, [
            json.dumps(dict(event="request_rejected", reason=r), sort_keys=True)
            for r in expected
        ])

    def test_denial_then_last_call_then_quota(self):
        t = self.t
        self.assertEqual(self.deliver(t.fixture(t.credential)), "denied")
        self.assertEqual(self.deliver(t.fixture(max_tokens=17)), "denied")
        t.send.assert_not_called()
        packet = t.fixture()
        self.assertEqual(self.deliver(packet), "completed")
        self.assertEqual(self.deliver(packet), "completed")  # lost ACK, cached reply
        self.assertEqual(self.deliver(t.fixture()), "quota_exhausted")
        t.send.assert_called_once()
        self.events("policy_denied", "policy_denied", "quota_exhausted")
        with closing(sqlite3.connect(t.cfg["state"])) as db:
            self.assertEqual(db.execute("SELECT id, status FROM attempts").fetchall(),
                             [(packet["job"]["id"], "completed")])

    def test_invalid_signature_expired_and_revoked(self):
        t = self.t
        packet = t.fixture()
        packet["approval"]["signature"] = t.credential
        self.assertEqual(self.deliver(packet), "denied")
        packet = t.fixture()
        with patch("time.time", return_value=packet["job"]["expires_at"]):
            self.assertEqual(self.deliver(packet), "denied")
        (t.home / (t.account + ".policy.json")).unlink()
        self.assertEqual(self.deliver(t.fixture()), "denied")
        t.send.assert_not_called()
        self.events("signed_operation_rejected", "signed_operation_rejected", "grant_unavailable")

    def test_malformed_input_and_untrusted_ids_are_never_echoed(self):
        for bad in (None, {}, {"job": {"account": [self.t.credential]}}):
            with self.assertRaises(ValueError):
                self.deliver(bad)
        for raw in ("{", json.dumps(dict(id=self.t.credential, body="secret\nforged event"))):
            result = executor.execute(raw, {}, None, credential_reader=self.fail)
            self.assertEqual(result["status"], "denied")
        diagnostics.rejected(self.t.credential)
        self.events(*(["malformed_packet"] * 3), "policy_denied", "policy_denied", "denied")

    def test_conflict_and_replay_cannot_spend_twice(self):
        t = self.t
        packet = t.fixture()
        self.assertEqual(self.deliver(packet), "completed")
        with closing(sqlite3.connect(t.cfg["state"])) as db, db:
            db.execute("DELETE FROM replies")
        self.assertEqual(self.deliver(packet), "duplicate_completed")
        with patch.object(test_controls, "uuid4") as generate:
            generate.return_value.hex = packet["job"]["id"]
            self.assertEqual(self.deliver(t.fixture(max_tokens=1)), "conflict")
        t.send.assert_called_once()
        self.events("duplicate_completed", "conflict")

    def test_post_dispatch_uncertainty_is_not_a_denial(self):
        t = self.t
        t.send.side_effect = TimeoutError(t.credential)
        packet = t.fixture()
        self.assertEqual(self.deliver(packet), "unknown")
        self.assertEqual(self.deliver(packet), "duplicate_unknown")
        self.assertEqual([json.loads(s) for s in self.out.getvalue().splitlines()], [
            dict(event="provider_result_unknown"),
            dict(event="request_rejected", reason="duplicate_unknown"),
        ])
        t.send.assert_called_once()

    def test_pre_dispatch_failures_and_broken_log(self):
        t = self.t
        with patch.object(secure, "check_box", side_effect=ValueError(t.credential)):
            self.assertEqual(self.deliver(t.fixture()), "unavailable")
        with patch.object(node.sqlite3, "connect", side_effect=sqlite3.Error(t.credential)):
            with self.assertRaises(sqlite3.Error):
                self.deliver(t.fixture())
        with patch.object(self.out, "write", side_effect=BrokenPipeError()):
            self.assertEqual(self.deliver(t.fixture(t.credential)), "denied")
        self.events("credential_unavailable", "journal_unavailable")
        t.send.assert_not_called()

    def test_empty_poll_and_malformed_relay_envelopes(self):
        t = self.t
        t._private_box()
        self.assertFalse(node.tick(t.home, lambda *_: {"packet": None}))
        for reply in (dict(packet=t.fixture()), dict(packet={}, ref=t.credential),
                      dict(profile=t.credential), None):
            with self.assertRaises(ValueError):
                node.tick(t.home, lambda *_: reply)
        self.events(*(["malformed_packet"] * 4))
        t.send.assert_not_called()
