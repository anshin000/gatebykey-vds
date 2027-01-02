"""Synthetic wire captures through enrollment, authorization, quotas and signing."""
import base64
import json
import os
import tempfile
import time
import unittest
from contextlib import redirect_stderr
from hashlib import sha256
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode
from uuid import uuid4

from nacl.exceptions import BadSignatureError
from nacl.signing import SigningKey

from gate_connector import executor, node, secure, selfhost, signing
from gate_connector import provider_catalog as catalog
from gate_connector.vision import MAX_IMAGE_BYTES, attach_image, image_type


def public(key):
    return key.verify_key.encode().hex()


def bundle(extra):
    data = json.loads(catalog.DATA)
    data["providers"] = sorted(data["providers"] + [extra], key=lambda item: item["id"])
    return secure.encode(data)


class CatalogBoundary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = self.home = Path(tmp.name)
        (home / "runtime").mkdir()
        executor.initialize(home / "runtime/journal.db")
        self.key, self.signer = SigningKey.generate(), SigningKey.generate()
        self.route = dict(project=str(uuid4()), tenant="sample", node=public(self.key))
        (home / "node.json").write_bytes(secure.encode(dict(self.route, url="https://gatebykey.com")))
        self.network = self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("offline")))
        self.https = self.enterContext(patch("http.client.HTTPSConnection"))
        self.http = self.https.return_value
        self.http.sock.getpeername.return_value = ("93.184.216.34", 443)
        self.response = self.http.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.log = self.enterContext(redirect_stderr(StringIO()))
        self.extra = dict(catalog.CATALOG["openai"], id="demo", name="Demo", status="community",
                          host="new.example.org")
        self.secrets = []

    def tearDown(self):
        self.network.assert_not_called()
        for value in self.secrets:
            self.assertNotIn(value, self.log.getvalue())

    def enroll(self, code, *, vision=False, allowed_model="demo", overrides=None, **options):
        record = self.extra if code == "demo" else catalog.CATALOG[code]
        origin = "https://" + (record["host"] or "payments.example.org")
        account = str(uuid4())
        if record["protocol"] == "chat-v1":
            policy = dict(operation="chat", origin=origin, models=[allowed_model], max_tokens=16, max_calls=2)
            if vision:
                policy["vision_models"] = ["demo"]
        else:
            policy = dict(operation=code + ".checkout", origin=origin, currencies=["EUR"], max_calls=2,
                          max_amount_minor=1100, max_total_minor={"EUR": 1200},
                          checkout_origin="https://" + (record["checkout_host"] or "pay.example.org"),
                          success_url="https://shop.example.org/ok", cancel_url="https://shop.example.org/cancel",
                          callback_url="https://shop.example.org/callback" if code == "betatransfer" else "")
        policy.update(overrides or {})
        path = self.home / "approval.json"
        path.write_bytes(secure.encode(dict(policy, provider=code)))
        args = SimpleNamespace(account=account, signer=public(self.signer), policy=path,
                               allow_origin=origin, sealed=None, **options)
        token, secret = uuid4().hex, uuid4().hex
        self.secrets.extend([token, secret])
        with patch.object(node, "hidden", side_effect=[token, secret]):
            selfhost.trust(self.home, self.key, args)
        return account, token, secret

    def route_for(self, account, operation):
        return dict(self.route, operation=operation, account=account, id=uuid4().hex,
                    expires_at=int(time.time()) + 60)

    def chat(self, account, inputs=None):
        route = self.route_for(account, "chat")
        if inputs is None:
            inputs = dict(model="demo", messages=[dict(role="user", content="synthetic-question")], max_tokens=4)
        box = secure.sealed_field(public(self.key), "request", dict(route=route, input=inputs))
        intent = dict(route, input={"sealed": box})
        return dict(approval=secure.sign(self.signer, "intent", intent), job=secure.chat_job(intent))

    def reply(self, packet, content="synthetic-answer"):
        if packet["job"]["operation"] == "chat":
            self.response.read.return_value = secure.encode(dict(
                choices=[dict(message=dict(role="assistant", content=content))],
                usage=dict(prompt_tokens=1, completion_tokens=1)))
        config = node.base_config(self.home)
        result = node.deliver(packet, config, self.key)
        for marker in self.secrets + ["synthetic-question", "synthetic-answer"]:
            self.assertNotIn(marker, json.dumps([packet, result]))
        return secure.verify(public(self.key), "reply", result)["result"]

    def test_signed_wait_is_opt_in_and_revocation_during_wait_blocks_dispatch(self):
        self.addCleanup(os.umask, os.umask(0o077))
        node.write(self.home / "node.key", self.key.encode())
        account, *_ = self.enroll("openai")
        packet = self.chat(account)
        seen = []

        def relay(url, action, signed):
            data = secure.verify(public(self.key), action, signed)
            if action == "complete":
                result = secure.verify(public(self.key), "reply", data["reply"])
                self.assertEqual(result["result"]["status"], "denied")
                return {}
            seen.append(data.get("wait"))
            if "wait" not in data:
                return {"packet": None}
            (self.home / (account + ".box")).unlink()
            return {"packet": packet, "ref": packet["job"]["id"]}

        self.assertFalse(node.tick(self.home, relay))
        for invalid in (-1, 11, 1.1, True):
            with self.assertRaises(ValueError):
                node.tick(self.home, relay, wait=invalid)
        self.assertTrue(node.tick(self.home, relay, wait=10))
        self.assertEqual(seen, [None, 10])
        self.https.assert_not_called()

    def test_lost_completion_ack_replays_signed_reply_without_second_dispatch(self):
        self.addCleanup(os.umask, os.umask(0o077))
        node.write(self.home / "node.key", self.key.encode())
        for code in ("openai", "stripe"):
            with self.subTest(provider=code):
                account, _, _ = self.enroll(code)
                if code == "openai":
                    packet = self.chat(account)
                    result = dict(choices=[dict(message=dict(role="assistant", content="synthetic-answer"))],
                                  usage=dict(prompt_tokens=1, completion_tokens=1))
                else:
                    packet = self.order(account, code)
                    result = dict(status="open", url="https://checkout.stripe.com/ok")
                self.response.read.return_value = secure.encode(result)
                before = self.http.request.call_count
                replies = []
                ref = packet["job"]["id"]

                def relay(url, action, signed):
                    data = secure.verify(public(self.key), action, signed)
                    self.assertEqual(data["project"], self.route["project"])
                    if action == "pull":
                        return dict(packet=packet, ref=ref)
                    self.assertEqual(action, "complete")
                    self.assertEqual(data["ref"], ref)
                    self.assertEqual(self.http.request.call_count, before + 1)
                    reply = secure.verify(public(self.key), "reply", data["reply"])
                    self.assertEqual(reply["approval"], secure.digest(packet["approval"]))
                    self.assertEqual(reply["result"]["status"], "completed")
                    replies.append(secure.encode(data["reply"]))
                    if len(replies) == 1:
                        raise ConnectionError("relay lost acknowledgement")
                    return {}

                with self.assertRaisesRegex(ConnectionError, "lost acknowledgement"):
                    node.tick(self.home, relay)
                self.assertTrue(node.tick(self.home, relay))
                self.assertEqual(len(replies), 2)
                self.assertEqual(replies[0], replies[1])
                self.assertEqual(self.http.request.call_count, before + 1)

    def test_inline_vision_requires_a_sealed_request_and_an_explicit_local_grant(self):
        image = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l1sAAAAASUVORK5CYII=")
        encoded = base64.b64encode(image).decode("ascii")
        inputs = attach_image(dict(model="demo", max_tokens=4,
                                   messages=[dict(role="user", content="synthetic-question")]), image)
        text_only, _, _ = self.enroll("openai")
        vision, _, _ = self.enroll("openai", vision=True)
        remote_image = json.loads(json.dumps(inputs))
        remote_image["messages"][-1]["content"][1]["image_url"]["url"] = "https://example.org/fixture.png"

        for account, rejected in ((text_only, inputs), (vision, remote_image),
                                  (vision, dict(inputs, model="unapproved"))):
            packet = self.chat(account, rejected)
            self.assertEqual(self.reply(packet), {"status": "denied"})
        self.https.assert_not_called()

        config = node.base_config(self.home)
        packet = self.chat(vision, inputs)
        self.assertNotIn(encoded, secure.encode(packet).decode())
        with patch.object(executor, "_send") as send:
            raw = secure.encode(dict(packet["job"], body=secure.encode(inputs).decode()))
            self.assertEqual(executor.execute(raw, config, config["state"], credential_reader=lambda _: {})["status"], "denied")
            send.assert_not_called()

        reply = self.reply(packet)
        self.assertEqual(reply["status"], "completed")
        self.assertNotIn(encoded, secure.encode(reply).decode())
        _, path, payload, _ = self.http.request.call_args.args
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(json.loads(payload), dict(model=inputs["model"], messages=inputs["messages"], max_completion_tokens=4))
        opened = secure.open_credentials(self.signer, secure.check_field(reply["sealed"]))
        self.assertEqual(opened["result"]["result"]["text"], "synthetic-answer")

    def test_jpeg_and_image_size_limits(self):
        jpeg = base64.b64decode(
            "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIs"
            "IxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIy"
            "MjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAAQABADASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAA"
            "AAf/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFQEBAQAAAAAAAAAAAAAAAAAABQf/xAAUEQEAAAAAAAAAAAAAAAAA"
            "AAAA/9oADAMBAAIRAxEAPwCOALiMf//Z"
        )
        self.assertEqual(image_type(jpeg), "image/jpeg")
        for invalid in (jpeg[:-2], jpeg + bytes(MAX_IMAGE_BYTES), bytes(64)):
            with self.subTest(length=len(invalid)), self.assertRaises(ValueError):
                image_type(invalid)

    def test_legacy_shape_still_gets_binding_on_new_enrollment(self):
        account = str(uuid4())
        policy = dict(operation="chat", origin="https://api.openai.com", models=["demo"],
                      max_tokens=16, max_calls=2)
        path = self.home / "approval.json"
        path.write_bytes(secure.encode(policy))
        args = SimpleNamespace(account=account, signer=public(self.signer), policy=path,
                               allow_origin=policy["origin"], sealed=None)
        with patch.object(node, "hidden", return_value=uuid4().hex):
            selfhost.trust(self.home, self.key, args)
        opened = secure.open_credentials(self.key, (self.home / (account + ".box")).read_bytes())
        self.assertIn("binding", opened)
        installed = self.home / (account + ".policy.json")
        installed.write_bytes(secure.encode(dict(policy, signer=args.signer, origin="https://api.arliai.com")))
        self.assertEqual(self.reply(self.chat(account))["status"], "unavailable")
        self.http.request.assert_not_called()

    def test_beta_checkout_rejects_port_and_special_names(self):
        account, _, _ = self.enroll("betatransfer")
        profile = node.base_config(self.home)["accounts"][account]
        for host in ("pay.example.org:8443", "pay.example", "pay.internal", "pay.onion", "pay.arpa"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                selfhost.check_profile(dict(profile, checkout_origin="https://" + host))

    def test_incomplete_grant_never_activates(self):
        def fail_policy(source, target):
            if target.name.endswith(".policy.json"):
                raise OSError("no space")
            link(source, target)

        link = os.link
        with patch.object(os, "link", side_effect=fail_policy), self.assertRaises(OSError):
            self.enroll("openai")
        self.assertEqual(list(self.home.glob("*.box")), [])
        self.assertEqual(list(self.home.glob("*.policy.json")), [])
        self.enroll("openai")

    def test_nonpublic_tls_peers_never_receive_http(self):
        for peer in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "100.64.0.1", "::1",
                     "fe80::1", "fd00::1", "::ffff:127.0.0.1", "224.0.0.1"):
            with self.subTest(peer=peer):
                account, _, _ = self.enroll("openai")
                self.http.sock.getpeername.return_value = (peer, 443)
                self.assertEqual(self.reply(self.chat(account))["status"], "unknown")
                self.http.request.assert_not_called()

    def test_arka_text_grant_denies_other_models_and_destinations_before_http(self):
        account, token, _ = self.enroll("arka", allowed_model="arka-1.3-max")
        body = dict(model="arka-1.3-max", max_tokens=7,
                    messages=[dict(role="user", content="synthetic-question")])
        for invalid in [dict(body, model="other"), dict(body, max_tokens=17)]:
            self.assertEqual(self.reply(self.chat(account, invalid))["status"], "denied")
        for change in ({"origin": "https://auth.builditomi.com"},
                       {"path": "/v1/chat/completions?ref=other"}):
            packet = self.chat(account, body)
            packet["job"].update(change)
            self.assertEqual(self.reply(packet)["status"], "denied")
        self.https.assert_not_called()
        self.http.request.assert_not_called()
        self.assertEqual(self.reply(self.chat(account, body))["status"], "completed")
        self.http.request.assert_called_once()
        self.assertEqual(self.https.call_args.args[0], "api.builditomi.com")
        method, path, raw, headers = self.http.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/chat/completions"))
        self.assertEqual(json.loads(raw), body)
        self.assertEqual(headers["Authorization"], "Bearer " + token)

    def test_chat_destinations_and_account_isolation(self):
        grants = {name: self.enroll(name) for name in catalog.CHAT_BASES}
        for name, (account, token, _) in grants.items():
            packet = self.chat(account)
            count = self.http.request.call_count
            reply = self.reply(packet)
            self.assertEqual(reply["status"], "completed")
            opened = secure.open_credentials(self.signer, secure.check_field(reply["sealed"]))
            self.assertEqual(opened["result"]["result"]["text"], "synthetic-answer")
            self.assertEqual(self.reply(packet), reply)
            self.assertEqual(self.http.request.call_count, count + 1)
            method, path, body, headers = self.http.request.call_args.args
            self.assertEqual(self.https.call_args.args[0], catalog.CATALOG[name]["host"])
            self.assertEqual((method, path), ("POST", catalog.CATALOG[name]["path"]))
            self.assertNotIn(token.encode(), body)
            self.assertEqual(headers["Authorization"], "Bearer " + token)
            self.assertEqual(set(headers), {"Content-Type", "Accept", "Authorization"})
            for other in self.secrets:
                if other != token:
                    self.assertNotIn(other, str(self.http.request.call_args))

    def test_relay_cannot_inject_or_swap(self):
        one, *_ = self.enroll("openai")
        two, *_ = self.enroll("arliai")
        for change in ({"account": two}, {"provider": "arliai"}, {"path": "/chat/completions"},
                       {"origin": catalog.CHAT_BASES["arliai"]}, {"headers": {"Authorization": "example"}}):
            packet = self.chat(one)
            packet["job"].update(change)
            self.assertEqual(self.reply(packet)["status"], "denied")
        self.http.request.assert_not_called()

    def test_box_stays_bound_after_policy_replacement(self):
        account, *_ = self.enroll("openai")
        path = self.home / (account + ".policy.json")
        profile = json.loads(path.read_bytes())
        profile.update(provider="arliai", origin="https://api.arliai.com")
        path.write_bytes(secure.encode(profile))
        self.assertEqual(self.reply(self.chat(account))["status"], "unavailable")
        del profile["provider"]
        path.write_bytes(secure.encode(profile))
        self.assertEqual(self.reply(self.chat(account))["status"], "unavailable")
        self.http.request.assert_not_called()

    def test_local_limit_edit_requires_new_grant(self):
        account, *_ = self.enroll("openai")
        path = self.home / (account + ".policy.json")
        profile = json.loads(path.read_bytes())
        path.write_bytes(secure.encode(dict(profile, max_calls=100)))
        self.assertEqual(self.reply(self.chat(account))["status"], "unavailable")
        self.http.request.assert_not_called()

    def test_no_redirect_or_credential_echo(self):
        account, token, _ = self.enroll("deepseek")
        self.response.status = 307
        self.assertEqual(self.reply(self.chat(account))["status"], "unknown")
        self.assertEqual(self.http.request.call_count, 1)
        self.response.status = 200
        self.assertEqual(self.reply(self.chat(account), token)["status"], "unknown")
        self.assertEqual(self.reply(self.chat(account))["status"], "quota_exhausted")
        self.assertEqual(self.http.request.call_count, 2)

    def test_external_catalog_needs_both_pins_and_owner_consent(self):
        key = SigningKey.generate()
        path, sig = self.home / "catalog", self.home / "signature"
        raw = bundle(self.extra)
        path.write_bytes(raw)
        sig.write_bytes(key.sign(b"GateByKey/providers/v1\0" + raw).signature)
        options = dict(catalog=path, catalog_sha256=sha256(raw).hexdigest(),
                       catalog_key=public(key), catalog_signature=sig)
        with self.assertRaises(ValueError):
            self.enroll("demo")
        with self.assertRaises(ValueError):
            self.enroll("demo", **dict(options, catalog_sha256="0" * 64))
        with self.assertRaises(BadSignatureError):
            self.enroll("demo", **dict(options, catalog_key=public(SigningKey.generate())))
        # A digest for edited bytes must not compensate for an old or wrong-scope signature.
        path.write_bytes(raw + b"\n")
        with self.assertRaises(BadSignatureError):
            self.enroll("demo", **dict(options, catalog_sha256=sha256(path.read_bytes()).hexdigest()))
        path.write_bytes(raw)
        sig.write_bytes(key.sign(raw).signature)
        with self.assertRaises(BadSignatureError):
            self.enroll("demo", **options)
        sig.write_bytes(key.sign(b"GateByKey/providers/v1\0" + raw).signature)
        self.assertFalse(list(self.home.glob("*.box")))
        account, *_ = self.enroll("demo", **options)
        path.unlink()
        self.assertEqual(self.reply(self.chat(account))["status"], "completed")
        self.assertEqual(self.https.call_args.args[0], "new.example.org")

    def test_independent_validation_even_if_digest_matches(self):
        for delta in ({"host": "api.openai.com"}, {"host": "127.0.0.1"}, {"path": "/chat/completions#x"},
                      {"headers": {}}, {"signer": "test"}, {"protocol": "stripe-checkout-v1"},
                      {"host": "api.openai.com@new.example.org"}, {"schema": True}):
            raw = bundle(dict(self.extra, **delta))
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                catalog.load(raw, sha256(raw).hexdigest())
        for raw in (catalog.DATA.replace(b'"schema":1', b'"schema":1,"schema":1', 1),
                    catalog.DATA.replace(b"api.openai.com", b"api.other.org"), b" " * (catalog.LIMIT + 1)):
            with self.assertRaises(ValueError):
                catalog.load(raw, sha256(raw).hexdigest())
        for name in ("onecapital", "nowpayments", "stripe", "betatransfer"):
            with self.assertRaises(ValueError):
                catalog.resolve(dict(provider=name, operation="chat", origin="https://api.openai.com"))

    def order(self, account, code, currency="EUR"):
        profile = node.base_config(self.home)["accounts"][account]
        route = self.route_for(account, profile["operation"])
        urls = {k: profile[k] for k in ("success_url", "cancel_url", "callback_url")}
        approval = secure.sign(self.signer, "intent", dict(route, input=dict(urls, amount_minor=1000, currency=currency)))
        del route["node"]
        if code == "stripe":
            data = {"mode": "payment", "success_url": urls["success_url"], "cancel_url": urls["cancel_url"],
                    "payment_method_types[0]": "card", "metadata[order_id]": route["id"],
                    "line_items[0][quantity]": "1", "line_items[0][price_data][currency]": currency.lower(),
                    "line_items[0][price_data][unit_amount]": "1000",
                    "line_items[0][price_data][product_data][name]": "Payment"}
        else:
            data = dict(orderId=route["id"], amount="10.00", currency=currency, urlResult=urls["callback_url"],
                        urlSuccess=urls["success_url"], urlFail=urls["cancel_url"], locale="en",
                        fullCallback="1", user_comment="Payment")
        job = dict(route, method="POST", version=1, path=catalog.CATALOG[code]["path"],
                   content_type="application/x-www-form-urlencoded", body=urlencode(data))
        return dict(job=job, approval=approval)

    def test_stripe_checkout_paths_require_the_returned_session(self):
        account, *_ = self.enroll("stripe")
        profile = node.base_config(self.home)["accounts"][account]
        sid = "cs_test_" + uuid4().hex
        for prefix in ("c", "g"):
            url = "https://checkout.stripe.com/" + prefix + "/pay/" + sid + "#fidFixture%20ok"
            payload = dict(status="open", url=url, id=sid)
            self.assertEqual(executor.project_response("stripe.checkout", payload, profile), {"checkout_url": url})
            for bad in (dict(payload, id="cs_test_different"), dict(payload, url=url.replace("/pay/", "/other/")),
                        dict(payload, url=url.replace("/" + prefix + "/", "/x/")),
                        dict(payload, url=url.replace("#", "?arg=x#")),
                        dict(payload, url=url.replace(".com/", ".com.example.org/"))):
                with self.assertRaises(ValueError):
                    executor.project_response("stripe.checkout", bad, profile)

    def test_checkout_projection_and_failed_sealing(self):
        for suffix in ("?extra=value", "#token={}", "#encoded={}"):
            account, token, _ = self.enroll("stripe")
            encoded = "".join("%{:02X}".format(ord(c)) for c in token)
            extra = suffix.format(encoded if "encoded" in suffix else token)
            url = "https://checkout.stripe.com/c/pay/cs_demo" + extra
            self.response.read.return_value = secure.encode(dict(status="open", url=url))
            self.assertEqual(self.reply(self.order(account, "stripe"))["status"], "unknown")
        account, _, _ = self.enroll("stripe")
        packet = self.order(account, "stripe")
        url = "https://checkout.stripe.com/c/pay/cs_demo#fixture%20valid"
        self.response.read.return_value = secure.encode(dict(status="open", url=url))
        with patch.object(node, "seal", side_effect=OSError()), self.assertRaises(OSError):
            self.reply(packet)
        count = self.http.request.call_count
        self.assertEqual(self.reply(packet)["status"], "duplicate_unknown")
        self.assertEqual(self.http.request.call_count, count)

    def test_usd_allowance_shared_by_chat_and_checkout_without_fx(self):
        caps = {"total": "10.01"}
        with self.assertRaises(ValueError):
            self.enroll("stripe", overrides=dict(usd_budget=caps))  # EUR
        account, *_ = self.enroll("stripe", overrides=dict(
            currencies=["USD"], max_total_minor={"USD": 4000}, usd_budget=caps))
        chat, *_ = self.enroll("openai", overrides=dict(
            usd_budget=caps, usd_rates={"demo": dict(input_per_million="1", output_per_million="2")}))
        self.response.read.return_value = secure.encode(dict(status="open", url="https://checkout.stripe.com/ok"))
        self.assertEqual(self.reply(self.order(account, "stripe", "USD"))["status"], "completed")
        self.assertEqual(self.reply(self.chat(chat))["status"], "completed")
        self.assertEqual(self.reply(self.order(account, "stripe", "USD"))["status"], "quota_exhausted")
        self.assertIn("usd_total", self.log.getvalue())
        self.assertEqual(self.http.request.call_count, 2)

    def test_both_checkouts_local_signing_amount_and_budget(self):
        for code in ("stripe", "betatransfer"):
            account, token, secret = self.enroll(code)
            profile = node.base_config(self.home)["accounts"][account]
            url = profile["checkout_origin"] + "/ok"
            self.response.read.return_value = secure.encode(dict(status="open", url=url, private=token))
            count = self.http.request.call_count
            packet = self.order(account, code)
            original = packet["job"]["body"]
            for change in (original + "&extra=1", original.replace("1000", "999").replace("10.00", "9.99")):
                packet["job"]["body"] = change
                self.assertEqual(self.reply(packet)["status"], "denied")
            packet["job"]["body"] = original
            self.assertEqual(self.reply(packet)["result"], {"checkout_url": url})
            self.assertEqual(self.reply(self.order(account, code))["status"], "quota_exhausted")
            self.assertEqual(self.http.request.call_count, count + 1)
            self.assertEqual(self.https.call_args.args[0], profile["origin"][8:])
            method, path, body, headers = self.http.request.call_args.args
            self.assertEqual(method, "POST")
            self.assertNotIn(secret, str(self.http.request.call_args))
            if code == "stripe":
                self.assertEqual(path, "/v1/checkout/sessions")
                self.assertEqual(headers["Authorization"], "Bearer " + token)
                self.assertEqual(headers["Idempotency-Key"], packet["job"]["id"])
                self.assertEqual(headers["Stripe-Version"], "2025-03-31.basil")
            else:
                self.assertEqual(path, "/api/payment?token=" + token)
                self.assertNotIn("Authorization", headers)
                self.assertNotIn("Stripe-Version", headers)
                self.assertIn("sign", parse_qs(body.decode()))
                wire = {key: values[0] for key, values in parse_qs(body.decode()).items()}
                signature = wire.pop("sign")
                self.assertEqual(signature, signing.betatransfer_sign(wire, list(wire), secret))
