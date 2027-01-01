"""Offline contract tests. Only synthetic configuration and a fake SDK boundary."""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import tempfile
import time
import tomllib
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import server


class TestTool(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = self.home = Path(tmp.name)
        self.route = dict(project=str(uuid4()), account=str(uuid4()), tenant="sample", node="ab"*32)
        self.config = dict(self.route, url=server.BASE, operation="chat")
        self.policy = dict(self.route, model="demo", max_tokens=8)
        self.token = uuid4().hex
        for file in ("client.json", "app.key", "binding.json"):
            (home / file).touch(mode=0o600)
        self.save()
        self.answer = {"status": "completed", "result": {"text": "ok"}}
        self.submit = Mock(side_effect=self.fake_submit)
        self.call = Mock(return_value={})
        self.open_reply = Mock(return_value=self.answer)
        signer = SimpleNamespace(verify_key=SimpleNamespace(encode=lambda: bytes.fromhex("cd"*32)))
        self.sdk = SimpleNamespace(private=lambda path: signer, decode=json.loads, submit=self.submit,
                                   call=self.call, open_chat_reply=self.open_reply)
        self.bridge = server.Bridge(home, self.sdk)

    def fake_submit(self, config, signer, token, ref, payload, *, trusted_node, transport):
        approval = {"data": {"id": ref, "expires_at": int(time.time()) + 90, "input": {"sealed": "fixture"}}}
        transport(config["url"], "submit", approval, token)
        return self.answer

    def save(self):
        (self.home / "client.json").write_text(json.dumps(self.config))
        (self.home / "binding.json").write_text(json.dumps(dict(policy=self.policy, project_key=self.token)))

    def invoke(self, **args):
        return self.bridge.invoke(server.TOOL, args)

    def test_wif_rejects_tls_debug_and_trust_overrides(self):
        for key in ("SSLKEYLOGFILE", "SSL_CERT_FILE", "SSL_CERT_DIR"):
            with self.subTest(key=key), patch.dict(server.os.environ, {key:"/unused"}, clear=True):
                with patch.object(server.ssl, "create_default_context") as context:
                    with self.assertRaises(ValueError):
                        server.cloud_exchange(wif=True)
                    with self.assertRaises(ValueError):
                        server.cloud_exchange(catalog=True)
                    context.assert_not_called()

    def test_only_sdk_get_retries_during_backups(self):
        outage=server.HTTPError("https://gatebykey.com",502,"unavailable",{},None)
        with patch.object(server.time,"sleep"), patch.object(server,"_cloud_exchange",side_effect=[outage,b"ok"]) as fn:
            self.assertEqual(server.cloud_exchange(catalog=True),b"ok")
            self.assertEqual(fn.call_count,2)
        with patch.object(server,"_cloud_exchange",side_effect=outage) as fn:
            with self.assertRaises(server.HTTPError):
                server.cloud_exchange(action="submit",catalog=True)
            fn.assert_called_once()

    async def test_fixed_request_and_fresh_identifiers(self):
        for _ in range(2):
            reply = await self.invoke(prompt="hello")
            self.assertEqual(reply["text"], "ok")
            args, kwargs = self.submit.call_args
            self.assertEqual(args[3], reply["request_id"])
            self.assertEqual(args[4], {"model":"demo","max_tokens":8,"messages":[{"role":"user","content":"hello"}]})
            self.assertEqual(kwargs["trusted_node"], self.route["node"])
        self.assertNotEqual(*[call.args[3] for call in self.submit.call_args_list])

    async def test_result_lookup_after_restart_never_submits_or_uses_a_new_id(self):
        ref = uuid4().hex
        self.call.side_effect = TimeoutError("synthetic lost reply")
        self.assertEqual(await self.invoke(prompt="synthetic prompt", request_id=ref),
                         {"status": "unknown", "request_id": ref})
        original = self.call.call_args.args[2]
        self.call.reset_mock(side_effect=True)
        self.bridge = server.Bridge(self.home, self.sdk)
        self.call.return_value = {"status": "sent", "reply": None}
        self.assertEqual(await self.invoke(request_id=ref), {"status": "pending", "request_id": ref})
        for answer in (self.answer, {"status": "duplicate_unknown"}, {"status": "quota_exhausted"}):
            self.call.return_value = {"reply": {"fixture": answer["status"]}}
            self.open_reply.return_value = answer
            reply = await self.invoke(request_id=ref)
            self.assertEqual(reply["status"], answer["status"])
            self.assertEqual(reply["request_id"], ref)
            if answer is self.answer:
                self.assertEqual(reply["text"], "ok")
            self.open_reply.assert_called_with(self.sdk.private(None), self.route["node"], original,
                                              self.call.return_value["reply"])
        self.submit.assert_called_once()
        self.assertTrue(all(call.args[1:] == ("result", {"ref": ref}, self.token)
                            for call in self.call.call_args_list))

    async def test_used_id_blocks_resubmission_across_bridges(self):
        ref = uuid4().hex
        other = server.Bridge(self.home, self.sdk)
        replies = await asyncio.gather(self.invoke(prompt="hello", request_id=ref),
                                       other.invoke(server.TOOL, {"prompt": "other intent", "request_id": ref}))
        self.assertCountEqual([reply["status"] for reply in replies], ["completed", "already_used"])
        self.call.assert_called_once()

    async def test_websocket_submission_records_approval_before_send_and_reuses_https_lookup(self):
        ref = uuid4().hex
        approval = {"data": {"id": ref, "expires_at": int(time.time()) + 90}}
        self.sdk.__package__ = "fixture_sdk"
        ws = object()

        @asynccontextmanager
        async def connect(role):
            self.assertEqual(role, "app")
            yield ws

        def drop_ack(sock, packet):
            self.assertIs(sock, ws)
            self.assertEqual(packet, {"token": self.token, "packet": approval})
            binding = server.binding_identity(self.config, self.sdk.private(None))
            self.assertEqual(server.lookup_request(self.home, binding, ref), (json.dumps(approval),))
            raise TimeoutError("synthetic lost acknowledgement")

        live = SimpleNamespace(build=Mock(return_value=approval),
                               wire=SimpleNamespace(connect=connect, send=AsyncMock(side_effect=drop_ack)))
        with patch.dict(server.os.environ, {"GBK_TRANSPORT": "wss"}), patch.object(server, "import_module", return_value=live):
            self.assertEqual(await self.invoke(prompt="hello", request_id=ref),
                             {"status": "unknown", "request_id": ref})
            self.call.return_value = {"reply": {"fixture": "completed"}}
            self.assertEqual(await self.invoke(request_id=ref),
                             {"status": "completed", "request_id": ref, "text": "ok"})
        self.submit.assert_not_called()
        live.wire.send.assert_awaited_once()
        self.call.assert_called_once_with(server.BASE, "result", {"ref": ref}, self.token)

    async def test_lookup_unknown_id_or_changed_binding_has_no_network_access(self):
        ref = uuid4().hex
        self.assertEqual(await self.invoke(request_id=ref), {"status": "request_not_found", "request_id": ref})
        self.call.assert_not_called()
        await self.invoke(prompt="hello", request_id=ref)
        self.call.reset_mock()
        self.config["account"] = self.policy["account"] = str(uuid4())
        self.save()
        self.assertEqual(await self.invoke(request_id=ref), {"status": "request_not_found", "request_id": ref})
        self.call.assert_not_called()

    async def test_lookup_distinguishes_relay_status_from_a_verified_reply(self):
        ref = uuid4().hex
        await self.invoke(prompt="hello", request_id=ref)
        self.call.return_value = {"status": "completed", "reply": None}
        self.assertEqual(await self.invoke(request_id=ref),
                         {"status": "result_unavailable", "relay_status": "completed", "request_id": ref})
        self.open_reply.assert_not_called()
        self.open_reply.side_effect = ValueError("synthetic wrong approval")
        self.call.return_value = {"status": "completed", "reply": {"fixture": "wrong request"}}
        self.assertEqual(await self.invoke(request_id=ref), {"status": "lookup_unavailable", "request_id": ref})

    async def test_journal_can_grow_beyond_the_config_file_size_limit(self):
        ref = uuid4().hex
        await self.invoke(prompt="hello", request_id=ref)
        with server.request_journal(self.home) as db:
            db.execute("INSERT INTO requests VALUES ('fixture-a','sample',0,?),('fixture-b','sample',0,?)",
                       ("x" * 40000, "x" * 40000))
        self.assertGreater((self.home / "mcp-requests.sqlite3").stat().st_size, 65536)
        self.call.return_value = {"reply": {"fixture": "completed"}}
        self.assertEqual(await self.invoke(request_id=ref), {"status": "completed", "request_id": ref, "text": "ok"})

    async def test_configure_checks_node_and_lease_before_prompting(self):
        (self.home / "binding.json").unlink()
        self.sdk.managed_identity = Mock(return_value="ef" * 32)
        with patch.object(server.sys.stdin, "isatty", return_value=True), \
                patch.object(server.sys.stderr, "isatty", return_value=True), patch("builtins.input") as ask:
            with self.assertRaises(ValueError):
                server.configure(self.home, self.sdk, "ef" * 32, "demo", 8)
            self.config["lease"] = str(uuid4())
            (self.home / "client.json").write_text(json.dumps(self.config))
            with self.assertRaises(ValueError):
                server.configure(self.home, self.sdk, self.route["node"], "demo", 8)
            ask.assert_not_called()
        self.assertFalse((self.home / "binding.json").exists())

    async def test_accidental_credentials_not_submitted(self):
        for text in (self.token, "sk-" + uuid4().hex, "sk_test_" + uuid4().hex,
                     "Bearer " + uuid4().hex, "-----BEGIN OPENSSH PRIVATE KEY-----"):
            self.assertEqual(await self.invoke(prompt="Check " + text), {"status": "invalid_input"})
        self.submit.assert_not_called()

    async def test_no_override_or_payment_tool(self):
        for args in ({}, {"prompt":""}, {"prompt":"z"*6001}, {"prompt":123}, {"prompt":"x","url":"https://example.com"},
                     {"request_id":"../wrong"}, {"request_id":""}, {"request_id":None},
                     {"request_id":uuid4().hex,"prompt":None},
                     {"prompt":"x","model":"other"}, {"prompt":"x","operation":"stripe.checkout"}):
            self.assertEqual(await self.invoke(**args), {"status":"invalid_input"})
        self.assertEqual(await self.bridge.invoke("checkout",{"prompt":"x"}), {"status":"invalid_input"})
        self.submit.assert_not_called()

    async def test_unicode_prompt_at_char_limit(self):
        prompt = "é" * 6000
        self.assertEqual(len(prompt), 6000)
        self.assertLessEqual(len(json.dumps(prompt, ensure_ascii=False).encode("utf-8")), 30000)
        reply = await self.invoke(prompt=prompt)
        self.assertEqual(reply["text"], "ok")
        self.submit.assert_called_once()
        self.assertEqual(self.submit.call_args.args[4]["messages"], [{"role": "user", "content": prompt}])

    async def test_unicode_and_encoded_size_rejections(self):
        over_chars = "é" * 6001
        self.assertEqual(len(over_chars), 6001)
        over_bytes = "\x00" * 5000 + "a"
        self.assertLessEqual(len(over_bytes), 6000)
        encoded_size = len(json.dumps(over_bytes, ensure_ascii=False).encode("utf-8"))
        self.assertGreater(encoded_size, 30000)
        for prompt in (over_chars, over_bytes):
            self.assertEqual(await self.invoke(prompt=prompt), {"status": "invalid_input"})
        self.submit.assert_not_called()

    async def test_modified_client_file_fails_closed(self):
        for key, value in (("node","ef"*32), ("url","https://example.com"), ("project",str(uuid4())),
                           ("account",str(uuid4())), ("tenant","other"), ("operation","stripe.checkout")):
            old = self.config[key]
            self.config[key] = value
            self.save()
            self.assertEqual(await self.invoke(prompt="hello"), {"status":"configuration_error"})
            self.config[key] = old
        self.submit.assert_not_called()

    async def test_do_not_retry_or_echo_errors(self):
        self.submit.side_effect = TimeoutError(self.token)
        reply = await self.invoke(prompt="hello")
        self.assertEqual(reply["status"], "unknown")
        self.assertNotIn(self.token, str(reply))
        self.submit.assert_called_once()
        self.submit.side_effect = self.fake_submit
        for status in ("quota_exhausted","denied","unavailable","unknown"):
            self.answer = {"status":status, "debug":self.token}
            reply = await self.invoke(prompt="hello")
            self.assertEqual(reply["status"], status)
            self.assertNotIn(self.token, str(reply))
        self.answer = {"status":"completed","result":{"text":self.token}}
        self.assertNotIn(self.token, str(await self.invoke(prompt="hello")))

    async def test_refuse_concurrent_calls(self):
        async with self.bridge.busy:
            self.assertEqual(await self.invoke(prompt="hello"), {"status":"busy"})
        self.submit.assert_not_called()

    def test_setup_refuses_unverified_node(self):
        (self.home / "binding.json").unlink()
        with patch("sys.stdin.isatty",return_value=True), patch("sys.stderr.isatty",return_value=True), \
                patch("getpass.getpass") as secret, self.assertRaises(ValueError):
            server.configure(self.home,self.sdk,"ff"*32,"demo",8)
        secret.assert_not_called()

    def test_client_snippets_only_reference_paths(self):
        home, sdk = self.home / "Project With Spaces", self.home / "sdk"
        def fragment(client):
            output = server.client_config(client, home, sdk)
            self.assertNotIn(self.token, output)
            return output
        codex = tomllib.loads(fragment("codex"))["mcp_servers"]["gatebykey"]
        claude = json.loads(fragment("claude"))["mcpServers"]["gatebykey"]
        claw = json.loads(fragment("openclaw"))["mcp"]["servers"]["gatebykey"]
        for item in (codex, claude, claw):
            self.assertEqual(item["args"], claude["args"])
            self.assertEqual(item["args"][-4:], ["--home",str(home),"--sdk",str(sdk)])
            self.assertNotIn("env", item)


if __name__ == "__main__":
    unittest.main()
