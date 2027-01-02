"""Synthetic tests of owner approval and sealed generation on a fresh self-hosted node."""

from contextlib import ExitStack, redirect_stderr
from io import StringIO
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from nacl.signing import SigningKey

import generation
from gate_connector import executor, media, node, secure, transport
from gate_connector.provider_catalog import CATALOG, SHA256, binding
from gate_connector.plan_data import CATALOG_SHA256, PLANS


def public(k):
    return k.verify_key.encode().hex()


class Generation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = self.home = Path(tmp.name)
        (home / "runtime").mkdir()
        executor.initialize(home / "runtime/journal.db")
        self.app, self.user, self.vds = (SigningKey.generate() for _ in range(3))
        ctx = dict(node=public(self.vds), tenant="test", project=str(uuid4()))
        node.write(
            home / "node.json", secure.encode(dict(ctx, url="https://gatebykey.com"))
        )
        account = str(uuid4())
        self.ctx = dict(ctx, account=account)
        self.policy = dict(
            models={"image": "demo", "video": "example"},
            limit=10,
            daily=10,
            approver=public(self.user),
        )
        self.profile = dict(
            provider="contentgenerator",
            operation="media",
            origin="https://contentgenerator.aigirlfactory.com",
            max_calls=20,
            signer=public(self.app),
            policy=self.policy,
        )
        node.write(home / (account + ".policy.json"), secure.encode(self.profile))
        self.marker = "cgk_live_" + "x" * 43
        node.write(
            home / (account + ".box"),
            secure.seal(
                ctx["node"],
                dict(
                    account=account,
                    project=ctx["project"],
                    binding=binding(self.profile),
                    credentials={"api_key": self.marker},
                ),
            ),
        )
        self.req = dict(type="image", model="demo", prompt="a blue circle")
        self.quote = dict(credits=7, usd=0.007, affordable=True)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(
            patch(
                "socket.socket.connect", side_effect=AssertionError("network disabled")
            )
        )
        self.https = self.stack.enter_context(patch("http.client.HTTPSConnection"))
        self.http = self.https.return_value
        self.http.sock.getpeername.return_value = ("93.184.216.34", 443)
        self.reply = self.http.getresponse.return_value.__enter__.return_value
        self.reply.status = 200

    def approved(self):
        plan = generation.draft(self.ctx, self.req, self.quote)
        return generation.review(plan, self.user, lambda details, ref: True)

    def send(self, body, order=None):
        msg = generation.packet(self.ctx, body, self.app, order)
        before = secure.encode(msg)
        self.assertNotIn(self.marker.encode(), before)
        self.assertNotIn(self.req["prompt"].encode(), before)
        reply = node.deliver(msg, node.base_config(self.home), self.vds)
        self.assertNotIn(self.marker.encode(), secure.encode(reply))
        return generation.result(self.ctx, msg, reply, self.app)

    def test_pins(self):
        self.assertEqual(SHA256, CATALOG_SHA256)
        self.assertEqual(set(CATALOG), set(PLANS))
        for name, plan in PLANS.items():
            src = CATALOG[name]
            self.assertEqual(src["path"], plan["path"])
            if src["host"]:
                self.assertEqual(src["host"], plan["host"])
            if "routes" in plan:
                self.assertEqual(plan["routes"], src["operations"])

    def test_seal_approve_once_and_retrieve(self):
        estimate = dict(
            type="image",
            quantity=1,
            charges_credits=False,
            required_credits=7,
            estimated_usd=0.007,
            affordable=True,
        )
        result = dict(
            type="image",
            status="succeeded",
            job_id="cgjob_21",
            credits_charged=7,
            assets=[{"id": 28}],
            private_data="unsafe",
        )
        self.reply.read.side_effect = [
            secure.encode(x) for x in (estimate, estimate, result, result)
        ]
        self.assertEqual(
            self.send(dict(action="estimate", type="image", model="demo"))["result"],
            self.quote,
        )
        signed = self.approved()
        got = self.send(**signed)["result"]
        self.assertFalse(got.pop("estimate_exceeded"))
        self.assertEqual(got["assets"], [28])
        self.assertNotIn("unsafe", str(got))
        method, path, body, headers = self.http.request.call_args.args
        self.assertEqual((method, path), ("POST", "/api/gf/generation-api/v1/images"))
        self.assertEqual(headers["Authorization"], "Bearer " + self.marker)
        self.assertEqual(
            secure.decode(body), dict(prompt=self.req["prompt"], model="demo", n=1)
        )
        self.assertEqual(
            self.send(dict(action="status", job_id="cgjob_21"))["result"], got
        )
        self.reply.status = 206
        self.reply.getheader.return_value = "bytes 0-2/3"
        self.reply.read.side_effect = [b"abc"]
        self.assertEqual(
            self.send(dict(action="asset", asset_id=28, offset=0))["result"]["base64"],
            "YWJj",
        )
        self.assertEqual(self.http.request.call_args.args[3]["Range"], "bytes=0-20479")
        with self.assertRaises(ValueError):
            self.send(**signed)
        self.assertEqual(self.http.request.call_count, 5)

    def test_price_change_never_starts(self):
        self.reply.read.return_value = secure.encode(
            dict(
                type="image",
                quantity=1,
                charges_credits=False,
                required_credits=8,
                estimated_usd=0.008,
                affordable=True,
            )
        )
        with self.assertRaises(ValueError):
            self.send(**self.approved())
        self.assertEqual(self.http.request.call_count, 1)
        self.assertTrue(self.http.request.call_args.args[1].endswith("/estimate"))

    def test_signed_usd_quote_reserved_before_estimate_and_submission(self):
        account = self.ctx["account"]
        self.profile["usd_budget"] = {"total": "0.007"}
        (self.home / (account + ".policy.json")).write_bytes(secure.encode(self.profile))
        (self.home / (account + ".box")).write_bytes(secure.seal(self.ctx["node"], dict(
            account=account, project=self.ctx["project"], binding=binding(self.profile),
            credentials={"api_key": self.marker})))
        self.reply.read.side_effect = [
            secure.encode(dict(type="image", quantity=1, charges_credits=False,
                               required_credits=7, estimated_usd=0.007, affordable=True)),
            secure.encode(dict(type="image", status="succeeded", job_id="cgjob_21",
                               credits_charged=7, assets=[])),
        ]
        with redirect_stderr(StringIO()) as events:
            forged = self.approved()
            forged["body"]["approval"]["data"]["quote"]["usd"] = 0.001
            with self.assertRaises(ValueError):
                self.send(**forged)
            self.http.request.assert_not_called()
            self.quote["usd"] = 0.007
            self.assertEqual(self.send(**self.approved())["result"]["credits_charged"], 7)
            with self.assertRaises(ValueError):
                self.send(**self.approved())
        self.assertEqual(self.http.request.call_count, 2)
        self.assertEqual([secure.decode(s) for s in events.getvalue().splitlines()], [
            dict(event="request_rejected", reason="media_approval"),
            dict(event="request_rejected", reason="usd_total"),
        ])

    def test_reject_unapproved_input_before_network(self):
        signed = self.approved()
        cases = [
            dict(action="models", host="elsewhere"),
            dict(action="status", job_id="cgjob_1"),
            dict(action="asset", asset_id=28, offset=0),
            dict(action="models", headers={}),
            dict(action="estimate", model="other", type="image"),
            dict(action="status", job_id="cgjob_1/other"),
        ]
        for item in cases:
            with self.assertRaises(ValueError):
                self.send(item)
        for changes in (
            dict(callback_url="https://example.org/"),
            dict(prompt="changed"),
            dict(n=2),
        ):
            with self.assertRaises(ValueError):
                self.send(dict(signed["body"], **changes), signed["order"])
        with self.assertRaises(ValueError):
            generation.review(
                generation.draft(self.ctx, self.req, self.quote),
                self.user,
                lambda *_: False,
            )
        other = dict(self.ctx, account=str(uuid4()))
        with self.assertRaises(ValueError):
            self.send(
                **generation.review(
                    generation.draft(other, self.req, self.quote),
                    self.user,
                    lambda *_: True,
                )
            )
        self.https.assert_not_called()

    def test_readonly_and_uncertain_debits(self):
        with self.assertRaises(ValueError):
            media.check_policy(
                dict(self.policy, approver=public(self.app)), public(self.app)
            )
        readonly = dict(self.policy, limit=0, daily=0, approver="")
        media.check_policy(readonly, public(self.app))
        with self.assertRaises(ValueError):
            media.validate(self.approved()["body"], readonly, {})
        with sqlite3.connect(":memory:") as db:
            media.reserve(db, "a", "ref", 7, 10)
            with self.assertRaises(ValueError):
                media.reserve(db, "a", "ref2", 7, 10)
            media.reserve(db, "b", "ref", 7, 10)

    def test_overrun_counts_against_the_next_reservation(self):
        quote = dict(
            type="image",
            quantity=1,
            charges_credits=False,
            required_credits=7,
            estimated_usd=0.007,
            affordable=True,
        )
        job = dict(
            type="image",
            status="succeeded",
            job_id="cgjob_21",
            credits_charged=11,
            assets=[],
        )
        self.reply.read.side_effect = [
            secure.encode(item) for item in (quote, job, quote)
        ]
        self.assertTrue(self.send(**self.approved())["result"]["estimate_exceeded"])
        with sqlite3.connect(self.home / "runtime/journal.db") as db:
            self.assertEqual(
                db.execute("SELECT credits FROM media_spend").fetchone()[0], 11
            )
        with self.assertRaises(ValueError):
            self.send(**self.approved())
        self.assertEqual(self.http.request.call_count, 3)

    def test_response_filter_and_bad_ranges(self):
        with self.assertRaises(ValueError):
            transport.filtered({"text": self.marker}, [self.marker])
        self.reply.status = 206
        self.reply.getheader.return_value = "bytes 1-3/4"
        with self.assertRaises(ValueError):
            media.read_chunk(self.reply, 0, [self.marker])
        self.reply.status = 302
        with self.assertRaises(ValueError):
            media.read_chunk(self.reply, 0, [self.marker])
