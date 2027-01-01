# GateByKey chat for Claude Code, Codex and OpenClaw

[MCP Registry listing](https://registry.modelcontextprotocol.io/v0.1/servers?search=com.gatebykey%2Fchat) · [Setup walkthrough](https://gatebykey.com/docs/mcp/)

To move an existing Python application to GateByKey, use the separate [migration tool](../migrate/README.md). It works from an isolated agent account without the application credentials.

Give an agent one tool, `gatebykey_chat`. It sends a prompt to one configured model or looks up an earlier request by ID. Your VDS checks the signed request, applies its local limits and uses its provider key. The agent cannot select another endpoint, pass headers, raise the output limit or request a payment through this tool.

[Claude Code](#claude-code) · [Codex](#codex) · [OpenClaw](#openclaw) · [Offline demo without an account](../../examples/agent-policy/README.md)

## What runs where

- **Agent host.** The MCP client starts this Python bridge over stdio. The bridge reads the application signing key, the GateByKey project key and an independently pinned VDS public key. The dashboard SDK signs and encrypts the request and verifies the reply. No inbound port is required.
- **GateByKey.** The relay handles encrypted chat packets and routing metadata. The provider API key stays on the VDS.
- **Dedicated VDS.** The existing connector polls over HTTPS, verifies requests and enforces the grant. Keep MCP packages off this host.

This is a tool integration. Your agent still needs its own normal model access. The agent, its model and any client history or tracing can see text that you send to the tool and the answer that it returns. The target model also processes the prompt. Treat model output as untrusted data.

**Protect the signer.** A client with shell or file access under the bridge's OS account may be able to read application keys. Use a separate, restricted application identity for untrusted agents. Keep the executable, Python environment, SDK and binding outside agent-writable directories. Where an OS launcher delegates access, restrict it to an administrator-owned command with fixed paths and no caller arguments. Use separate grants for agents with different budgets. Limit tool access and review client approvals. [Trust boundaries](../../SECURITY.md).

## Set up the application host

Use Python 3.12+ and a reviewed checkout containing this directory. The first source prerelease (v0.2.0-rc.5) predates the working bridge and contains the offline example. The bridge requires the application SDK from your [GateByKey dashboard](https://gatebykey.com/dashboard/). The public VDS package and the SDK have a module of the same name. Keep them in separate directories.

1. [Pair your test VDS](../../INSTALL.md#3-pair-with-a-project). Compare the public node key on the VDS console with the dashboard over an independent channel. Record that verified public key for the binding step.
2. On the application host, check the dashboard's SHA-256 for the downloaded connector ZIP before extracting it into a dedicated SDK directory. It must contain `gate_connector/selfhost.py` with `submit`. Use a private application directory outside your checkout. The paths below are local examples. Run as the application account.

```sh
umask 077
BRIDGE="$HOME/gatebykey-vds/integrations/mcp"
SDK="$HOME/gbk-sdk"
APP="$HOME/.config/gatebykey/agent-a"
PY="$HOME/.venvs/gbk-mcp/bin/python"
mkdir -p "$APP"
chmod 700 "$APP"
python3 -m venv "$HOME/.venvs/gbk-mcp"
"$PY" -m pip install -r "$SDK/gate_connector/requirements-selfhost.txt" -r "$BRIDGE/requirements.txt"
(cd "$SDK" && "$PY" -EB -m gate_connector.selfhost --home "$APP" app-key)
```

3. Generate an application key only for a new identity. If you already have the correct `app.key`, skip the last command and use that private app directory. Send only its public signing key to the VDS operator. Never copy the VDS private key to the app host.
4. Issue a chat-only project grant for the application host's actual outbound IP. Save its `client.json` in the private app directory. On the VDS, [authorize the application](../../INSTALL.md#4-authorize-one-provider) with a suitable [chat policy](../../gate_connector/chat.example.json). Begin with a test provider account and a small allowance. Confirm the VDS service is polling.
5. On the application host, replace the example values below with the independently verified VDS public key and one exact allowed model ID. Check the displayed project and account IDs against your dashboard. The hidden prompt accepts the **GateByKey project key**. Never provide a provider API key to the bridge.

```sh
chmod 600 "$APP/client.json" "$APP/app.key"
gbk_mcp() { "$PY" -IB "$BRIDGE/server.py" --home "$APP" --sdk "$SDK" "$@"; }
gbk_mcp --configure --node VERIFIED_NODE_PUBLIC_HEX --model ALLOWED_MODEL_ID --max-tokens 128
gbk_mcp --check
```

The check validates local files without sending a request. The application stores its project key in `binding.json` in the private directory. Protect that file like `app.key`. A changed node, project, operation or account requires review. For rotation, configure a new private directory and grant, verify the new client and revoke the old grant. The installer will not overwrite an existing binding.

### Windows PowerShell

Use an access-controlled folder on the application host and a separate account where appropriate. Windows permissions use ACLs. The bridge enforces directory and file mode restrictions on POSIX. After completing the same pairing, SDK download and grant steps, use absolute paths for the client and a private user folder outside the workspace.

```powershell
$Bridge = "$HOME\gatebykey-vds\integrations\mcp"
$Sdk = "$HOME\gbk-sdk"
$App = "$env:LOCALAPPDATA\GateByKey\agent-a"
$Python = "$env:LOCALAPPDATA\GateByKey\venv\Scripts\python.exe"
New-Item -ItemType Directory -Force -Path $App | Out-Null
py -3.12 -m venv "$env:LOCALAPPDATA\GateByKey\venv"
& $Python -m pip install -r "$Sdk\gate_connector\requirements-selfhost.txt" -r "$Bridge\requirements.txt"
# Only for a new application identity. Give the public key to the VDS operator.
Push-Location $Sdk
try { & $Python -EB -m gate_connector.selfhost --home $App app-key } finally { Pop-Location }
# Save client.json under $App and authorize this app on the VDS before continuing.
function Invoke-GateByKeyMcp { & $Python -IB "$Bridge\server.py" --home $App --sdk $Sdk @args }
Invoke-GateByKeyMcp --configure --node VERIFIED_NODE_PUBLIC_HEX --model ALLOWED_MODEL_ID --max-tokens 128
Invoke-GateByKeyMcp --check
```

In the examples below, replace `gbk_mcp` with `Invoke-GateByKeyMcp` on Windows. The generated fragments contain local paths only. Merge them with existing client settings. Do not overwrite your other servers or commit personal paths.

## Claude Code

Generate a JSON fragment with `gbk_mcp --client claude`. Save it to a private file and pass it to the CLI.

```sh
gbk_mcp --client claude > "$APP/claude-mcp.json"
claude --mcp-config "$APP/claude-mcp.json"
```

Check `/mcp`, then approve the single tool when prompted. On slow links, allow enough time for the SDK's polling window. [Claude Code MCP documentation](https://code.claude.com/docs/en/mcp).

## Codex

Run `gbk_mcp --client codex` and merge the generated `[mcp_servers.gatebykey]` table into your user `~/.codex/config.toml`. Restart the client and check with `codex mcp list` or `/mcp`. The table limits discovery to the chat tool and sets a 150-second tool timeout. [Codex MCP documentation](https://developers.openai.com/codex/mcp/).

## OpenClaw

Run `gbk_mcp --client openclaw` and merge the generated `mcp.servers.gatebykey` entry into your active OpenClaw configuration. Use the same absolute paths on the host where OpenClaw launches tools. Check the connection with `openclaw mcp probe gatebykey`. Review tool approvals and start a fresh session. [OpenClaw MCP documentation](https://docs.openclaw.ai/tools/mcp).

## First request

Ask the client to call the GateByKey chat tool once with “Reply with OK.” A successful tool result contains `status`, `request_id` and `text`. Sending a new prompt can incur a provider charge. The tool exposes one user message with up to 6,000 characters.

## Recover after a timeout

Generate a unique ID for the logical intent and save it **before** calling the tool. A prompt alone still works and the bridge assigns an ID, which the agent receives with the result. If the client times out before it receives anything, the ID saved by the agent is what makes lookup possible.

```json
{"prompt":"Reply with OK.","request_id":"82d83e75d4c84cd392b7b2c4dc89017a"}
```

Check that same request with just its ID. Lookup only reads the relay result. It cannot queue work or spend a call from the grant. Submitting a prompt again with a used ID returns `already_used` and does not send it to the provider.

```json
{"request_id":"82d83e75d4c84cd392b7b2c4dc89017a"}
```

Keep `mcp-requests.sqlite3` in the same private application directory as the binding. The bridge records the sealed request before dispatch so that it can verify a later reply after restart. The journal stores neither prompts in plaintext nor results, provider keys or project tokens. Expired sealed requests are cleared on later submissions. Their IDs stay reserved. The relay can remove the encrypted reply when it expires, usually 90 seconds after submission on the dashboard SDK path. After that, a lookup may return `result_unavailable` with the relay's recorded status instead of a verified reply. Requests sent before this bridge version have no local receipt.

| Status | What to check |
| --- | --- |
| `invalid_input` / `busy` | Use a nonempty prompt or a valid request ID. Let the active prompt finish before submitting another. |
| `configuration_error` | Check file access, pinned identities and the grant. Run the local check again. |
| `access_refused` | Verify the project key, revocation status and the application's actual egress IP. |
| `denied` | Compare the app signer, model and token ceiling with the policy on the VDS. |
| `quota_exhausted` | The node's grant allowance is exhausted. Review the budget with the operator. |
| `already_used` / `conflict` | The ID is already in use. Check it with `request_id` alone. |
| `pending` | The relay still has the request in its queue or has sent it to the node. Check the same ID again. |
| `result_unavailable` | Only the relay's recorded status is available. The response includes it as `relay_status`. |
| `request_not_found` | The current binding has no local receipt for the ID. Check the ID and the original application directory. |
| `lookup_unavailable` | The lookup failed or the reply could not be verified. The agent can try the same read-only lookup again. |
| `unknown`, `duplicate_unknown`, `unavailable`, timeout or disconnect | Reconcile the original ID with provider activity and the VDS journal before sending a new intent. |

The bridge rejects prompts containing the configured project token or common key and bearer-token formats. This check is a guard against accidental pastes. It cannot detect every secret, encoded credential or personal detail. Review text before sending it. The selected model provider receives the prompt.

## Verification

Run the offline contract tests in the bridge environment with `python -B -m unittest discover -s integrations/mcp -v` from the repository root. The tests cover timeouts, concurrent reuse of an ID and recovery after restarting the bridge. CI uses a stub SDK for these tests and the public connector fixture for the [offline demo](../../examples/agent-policy/README.md).

A separate integration check used Claude Code 2.1.96, Codex CLI 0.159.0-alpha.12.1 and OpenClaw 2026.12.24 in isolated Windows profiles. The installed clients called the tool through the dashboard SDK, the HTTPS relay and a local instance of the public node. Codex used its app-server tool API. Claude Code and OpenClaw used deterministic model fixtures to request the tool and consume its reply. The downstream provider was simulated. The test exercised signed chat, model denial, quota enforcement and revocation without paid inference.
