<p align="center">
  <a href="https://gatebykey.com/"><img src="docs/banner.jpg" width="100%" alt="GateByKey VDS connector — Give apps access. Keep the keys."></a>
</p>

<p align="center"><strong>Give apps and AI agents limited access to model and payment APIs without putting provider keys in app code.</strong></p>

- **Cloud** runs without a server of your own. GateByKey stores the provider keys and uses them for authorized operations.
- **Private** uses the open-source connector in this repository. The connector uses keys on a dedicated VDS you choose, whether you bring your own server or rent one. Enchant’s hosted relay delivers encrypted chat.

**[Cloud Free · connect with Claude Code](INTEGRATIONS.md)** · [Промпт на русском](INTEGRATIONS.md#промпт-для-claude-code)

Use your own provider account without running a server. Cloud supports text chat with OpenAI, Anthropic Claude, Google Gemini, Groq, Mistral AI, xAI Grok, MiniMax, Z.ai Coding, DeepSeek and ArliAI, plus one-time payment links with Stripe, BetaTransfer, OneCapital and NOWPayments. [ContentGenerator](GENERATION.md) supports image and video jobs with separate owner approval. Enter your restricted credentials in the local owner window. The client encrypts them before upload. A Cloud worker can decrypt them during authorized operations. Your provider charges you directly.

Choose [OpenAI WIF](WIF.md) to use your own OpenAI project without storing a provider key, or [try the simulator](CLOUD.md) without a provider account. The free beta accepts **16 users**. Each user can connect up to ten catalog integrations, plus one WIF project and one simulator. The same local Cloud profile shares one seat and a total of 10 attempts per minute and 5,000 per 24 hours. An idle integration disconnects after 30 days. Existing users can still add integrations when enrollment closes.

<p align="center">
  <a href="PROMPTS.md"><strong>Copy a prompt · Промпты</strong></a> &nbsp; · &nbsp;
  <a href="examples/agent-policy/README.md">Offline MCP demo</a> &nbsp; · &nbsp;
  <a href="INSTALL.md">Install</a> &nbsp; · &nbsp;
  <a href="https://github.com/anshin000/gatebykey-providers"><strong>GateByKey Providers →</strong></a> &nbsp; · &nbsp;
  <a href="https://github.com/anshin000/gatebykey-providers/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22%20no%3Aassignee%20-linked%3Apr"><strong>First issues in Providers</strong></a>
</p>

<p align="center">
  <a href="https://github.com/anshin000/gatebykey-vds/actions/workflows/debian.yml"><img alt="Check node" src="https://github.com/anshin000/gatebykey-vds/actions/workflows/debian.yml/badge.svg?branch=main"></a> &nbsp;
  <a href="https://github.com/anshin000/gatebykey-vds/actions/workflows/mcp.yml"><img alt="Check MCP" src="https://github.com/anshin000/gatebykey-vds/actions/workflows/mcp.yml/badge.svg?branch=main"></a> &nbsp;
  <a href="https://glama.ai/mcp/servers/anshin000/gatebykey-vds"><img alt="GateByKey Chat on Glama" src="https://glama.ai/mcp/servers/anshin000/gatebykey-vds/badges/score.svg"></a> &nbsp;
  <a href="https://github.com/anshin000/gatebykey-vds/releases">Releases</a> ·
  <a href="LICENSE">Apache 2.0</a> ·
  <a href="FAQ.md">Q&amp;A</a> · <a href="FAQ.ru.md">Вопросы и ответы</a> ·
  <a href="SECURITY.md">Security</a> ·
  <a href="CONTRIBUTING.md">Contribute</a> ·
  <a href="https://gatebykey.com/">GateByKey.com</a>
</p>

**GateByKey VDS** runs on your dedicated Debian 13 server. It polls for signed requests over outbound HTTPS and needs **no inbound port**. You decide which models, payment amounts and destinations each application can use.

**Which repo do I need?** [GateByKey Providers](https://github.com/anshin000/gatebykey-providers) lists the API hosts, paths and protocols. This connector includes a reviewed copy and enforces your local permissions. For example, the [Stripe record](https://github.com/anshin000/gatebykey-providers/blob/main/payments/stripe/provider.json) defines the checkout endpoint. [Your VDS policy](gate_connector/stripe.example.json) sets the amount you allow.

[Choose a provider](docs/providers.md) · [Suggest any LLM](https://github.com/anshin000/gatebykey-providers/issues/new?template=llm.yml) · [Request a payment provider](https://github.com/anshin000/gatebykey-providers/issues/new?template=provider.yml) · [Connect an agent](integrations/mcp/README.md) · [Optional OpenBao protection](OPENBAO.md)

> **Release candidate for public review.** Start with synthetic credentials. The [encrypted chat](https://gatebykey.com/#llm-demo), [checkout](https://gatebykey.com/#demo) and local policy demos make no live purchases or model calls.

**What if the relay, your application or the VDS is compromised?** [Compare the risks and controls](FAQ.md#security) · [Ask a question](https://github.com/anshin000/gatebykey-vds/issues/new?template=question.yml) · [Contribute an answer](CONTRIBUTING.md#community-qa). [Report suspected vulnerabilities privately](https://github.com/anshin000/gatebykey-vds/security/advisories/new).

## Private in production

Choose Private on your own VDS when your application needs separate, revocable grants for projects and can use full-text chat responses. Verify the node key independently. The provider key stays on your VDS, and the hosted relay delivers encrypted chat. Test denial and revocation, full-response latency and the effect of a relay outage against your workload. [Trust boundaries](https://gatebykey.com/security/#own-vds) · [Chat format](https://gatebykey.com/docs/#input)

Enchant used API Gate in studio projects before GateByKey launched publicly. In the 30 days measured through December 31, 2026, the studio’s internal API Gate logs recorded **118,106 successful requests across 15 production projects**. [Production history](https://gatebykey.com/security/#public-launch) · [Enchant case study](https://www.enchantstartup.com/gatebykey)

In a separate recovery drill, an existing connector received its first encrypted chat reply via Finland **3.4 seconds** after the stop command at the French test relay. The drill used a dedicated test domain and a simulated model. The hosted relay has a primary site, automatic production failover is on the roadmap, and there is no published uptime SLA. [Recovery drill](https://gatebykey.com/security/#recovery-drill) · [Availability and backups](https://gatebykey.com/security/#availability)

## Choose a connection

| What you want to do | Start here | What you need |
| --- | --- | --- |
| Use your provider credentials without a VDS | [Cloud Free](INTEGRATIONS.md) | Linux desktop, Python 3.12+, Authenticator and a restricted provider credential. |
| Connect an OpenAI project by federation | [OpenAI WIF](WIF.md) | Project administration and an owner-approved paid probe. |
| Test a Python integration without a VDS or provider key | [Cloud Free](CLOUD.md) | A test project, a Linux desktop and local confirmation. Available in v0.3.0-rc.3. |
| Call one fixed OpenAI model from Python on your own infrastructure | [Free](FREE.md) | Your own VDS, an OpenAI key and a supported Linux project. Machine registration needs no dashboard login. You pay for server and model usage. |
| Set up the same type of chat on an existing rental or Studio node | [Connect preview](CONNECT.md) | The project owner approves the app in the dashboard and the operator authorizes its profile. A live test call may incur charges. |
| Set your own chat or one-time checkout policy | [Private setup](https://gatebykey.com/quickstart/#manual-private) | A dashboard account, authenticator, VDS and an approved [provider profile](docs/providers.md). The application SDK comes from the dashboard. |

**Choosing a provider?** Browse the [LLM directory and signup options](https://github.com/anshin000/gatebykey-providers/blob/main/docs/llms.md). ArliAI, DeepSeek, Google Gemini, Groq, Mistral AI and xAI Grok are experimental. This checkout also adds [BuildItOmi Arka 1.3 Max](docs/providers.md#builditomi-arka-13-max) for Private text chat after rc.3. The [offline profile tests](tests/test_provider_catalog.py) use simulated provider responses.

**Adding a tool to a coding agent?** The [MCP bridge](integrations/mcp/README.md) exposes `gatebykey_chat` for a configured project. The agent can send a prompt or check a previous request by ID. It still needs its own model access and can read tool inputs and results. Try the [offline policy demo](examples/agent-policy/README.md) without a provider account.

The open-source connector runs on the VDS. The hosted relay carries encrypted Private chat and sees routing metadata. The model provider processes readable text and, with an image-enabled grant, the image. Checkout uses signed order data. Use the Private SDK to encrypt chats. The documented chat formats return one complete text answer without streaming or model tool calls. Call and output-token limits do not guarantee a maximum provider bill.

## Private chat compatibility

| What you want to send | VDS connector | Application SDK and setup |
| --- | --- | --- |
| Text prompts | [v0.3.0-rc.2](https://github.com/anshin000/gatebykey-vds/releases/tag/v0.3.0-rc.2) or a compatible later build | Download the Private SDK from the dashboard. Use the [Private setup](https://gatebykey.com/quickstart/#manual-private) and [text example](https://gatebykey.com/docs/#input). |
| One JPEG or PNG and a question | [v0.3.0-rc.3](https://github.com/anshin000/gatebykey-vds/releases/tag/v0.3.0-rc.3) | The Private SDK's sealed `submit` method accepts a structured message. Follow the [image guide](docs/providers.md#analyze-an-image-in-private-chat) to prepare it and approve an OpenAI model on the VDS. |

Use the [signed release ZIP](https://github.com/anshin000/gatebykey-vds/releases/tag/v0.3.0-rc.3) for a dedicated Debian 13 node. [Verify the signature](OPERATIONS.md#verify-the-release) before [installation](INSTALL.md). The v0.3.0-rc.2 archive predates image attachments. Each attachment is limited to 20 KiB and 2,048 pixels per side. The current dashboard SDK can send the structured input through `submit`. The downloadable CLI does not yet include `--image`.

## Integrate with Claude Code

[All prompts in English](PROMPTS.md#en) · [Все промпты на русском](PROMPTS.md#ru) · [Todos los prompts en español](PROMPTS.md#es) · [Move a key from .env](PROMPTS.md#move-a-key-from-env)

### GateByKey Free on your own VDS

Open your stopped Python chat project in Claude Code or Codex. Replace `my-vds` with your verified SSH alias and copy one prompt. These examples assume the key is already in `~/.gatebykey/import/openai.key` on your VDS. They register the app and check connectivity without a paid model call.

**English**

```text
Connect this Python project to GateByKey Free.
https://github.com/anshin000/gatebykey-vds
Follow CLAUDE.md and FREE.md. Use my verified SSH alias my-vds.
The OpenAI key is on the VDS. Register the app, install the connector,
update the code and check connectivity. Make no model calls.
Never open or print secrets.
```

**Русский** · Замените `my-vds` на свой SSH-алиас. [Если ключ пока в .env](PROMPTS.md#перенос-ключа-из-env), используйте промпт для переноса.

```text
Подключи этот Python-проект к GateByKey Free.
https://github.com/anshin000/gatebykey-vds
Следуй CLAUDE.md и FREE.md. Используй мой SSH-алиас my-vds.
Ключ OpenAI уже на VDS. Зарегистрируй проект, установи коннектор,
обнови код и проверь связь без вызова модели.
Не открывай и не выводи секреты.
```

[Requirements and setup](FREE.md#before-the-agent-runs) · [Same-host installation](PROMPTS.md#app-and-connector-on-the-same-vds) · [Check an existing connection](PROMPTS.md#check-an-existing-connection)

Free supports Python text chat with one fixed OpenAI model. You pay for your VDS and OpenAI usage. No operator approval or subscription is needed. Agents should read [CLAUDE.md](CLAUDE.md) first.

### Connect a rented VDS or a Studio node

[GateByKey Connect](CONNECT.md) requires both your approval in the dashboard and authorization from the operator. These prompts allow one potentially billable test call after both approvals. Use a stopped Python text chat project.

**English · Existing rental**

```text
Connect this Python project to GateByKey using the VDS I already rent.
https://github.com/anshin000/gatebykey-vds
Follow CLAUDE.md and CONNECT.md. Show me the pairing code and wait for
my dashboard approval and the operator’s authorization. Only then make
one test call, which may incur a charge. Do not retry it.
Do not start a new rental or read or print secrets.
```

**Русский · Уже арендованный VDS**

```text
Подключи этот Python-проект к GateByKey через уже арендованный VDS.
https://github.com/anshin000/gatebykey-vds
Следуй CLAUDE.md и CONNECT.md. Покажи мне код подключения и дождись
моего подтверждения в кабинете и разрешения оператора. Только после
этого выполни один тестовый запрос. Он может быть платным. Не повторяй его.
Не оформляй новую аренду, не читай и не выводи секреты.
```

<details>
<summary><strong>Studio node · Узел Studio</strong></summary>

**English** · Replace `NODE_PUBLIC_HEX` with the node’s public key verified directly with the [operator](CONNECT.md#project-owner-and-operator-only).

```text
Connect this Python project to GateByKey using my existing Studio node.
https://github.com/anshin000/gatebykey-vds
Follow CLAUDE.md and CONNECT.md. Use Studio mode with the verified
public node key NODE_PUBLIC_HEX. Show me the pairing code and wait for
my dashboard approval and the operator’s authorization. Only then make
one test call, which may incur a charge. Do not retry it.
Do not rent a VDS or read or print secrets.
```

**Русский** · Замените `NODE_PUBLIC_HEX` на открытый ключ узла, который вы сверили с [оператором](CONNECT.md#project-owner-and-operator-only).

```text
Подключи этот Python-проект к GateByKey через мой действующий узел Studio.
https://github.com/anshin000/gatebykey-vds
Следуй CLAUDE.md и CONNECT.md. Используй режим Studio и проверенный
открытый ключ узла NODE_PUBLIC_HEX. Покажи мне код подключения и дождись
моего подтверждения в кабинете и разрешения оператора. Только после
этого выполни один тестовый запрос. Он может быть платным. Не повторяй его.
Не арендуй VDS, не читай и не выводи секреты.
```

</details>

### Prepare offline

[Try the one-file walkthrough](examples/offline-integration/README.md) to see the edits in a disposable project before connecting a VDS.

[Check compatibility without edits](PROMPTS.md#check-compatibility-offline) or use one of these prompts to **change the source code** in a development copy.

**English**

```text
Integrate GateByKey into this Python chat project.
https://github.com/anshin000/gatebykey-vds
Follow CLAUDE.md, apply the offline integration and verify it.
Leave credentials and production untouched.
```

**Русский**

```text
Интегрируй GateByKey в этот Python-проект.
https://github.com/anshin000/gatebykey-vds
Следуй CLAUDE.md, примени и проверь интеграцию офлайн.
Не трогай секреты и продакшен.
```

Git and Python 3.12+ are enough to prepare supported OpenAI / AsyncOpenAI text chat calls. No preconfigured MCP server, account or provider key is needed. The installer adds a local adapter and rewrites supported imports and client constructors. Your app will **require a GateByKey binding** before it can call a real model. The [owner activates it separately](integrations/migrate/ACTIVATE.md). For an existing key transfer, choose the [isolated migration](integrations/migrate/README.md) on an unmodified copy instead.

## See the node enforce a limit

![An unapproved model is denied. One approved request succeeds. The next hits the quota. Only one simulated provider call occurs.](examples/agent-policy/demo.gif)

[Reproduce these results with MCP or the LangChain tool adapter](examples/agent-policy/README.md). The example runs the node's real policy checks using synthetic signed requests and a mock provider. No account or VDS is required.

[Race two requests for the last call](examples/quota-race/README.md). Pause the mock provider and check that the other request gets `quota_exhausted` before the first reply arrives.

On the current VDS branch you can [set a USD budget per application signing key](OPERATIONS.md#usd-budgets) and [inspect rejection reasons](OPERATIONS.md#rejected-requests). Run the [denial tests](tests/test_denial_log.py) and [budget tests](tests/test_usd_budget.py) offline. Older release archives need an update to support these controls.

## Connect your agent

**Moving an existing app?** [Stage a Python chat migration with one prompt](integrations/migrate/README.md) from Claude Code, Codex or OpenClaw. The owner selects the deployment and authorizes one test call. The agent can start that migration and check the outcome without reading your key or editing your project.

The [application-side MCP bridge](integrations/mcp/README.md) exposes one tool, <code>gatebykey_chat</code>. Choose a model and output limit locally. Your VDS checks the signed request against its own policy before using the provider key. The bridge uses the application SDK from the dashboard. It runs on your application host and opens no network listener.

[Claude Code](integrations/mcp/README.md#claude-code) · [Codex](integrations/mcp/README.md#codex) · [OpenClaw](integrations/mcp/README.md#openclaw) · [MCP checks](https://github.com/anshin000/gatebykey-vds/actions/workflows/mcp.yml)

## How a request reaches the provider

![Connection directions. Your app submits a signed job to GateByKey. Your VDS polls GateByKey and opens its own HTTPS connection to the provider.](docs/request-path.svg)

<details>
<summary>Connection directions and data visible to the relay (text version)</summary>

1. Your app connects to the GateByKey relay and submits a signed request.
2. Your VDS opens an outbound HTTPS connection to poll the relay. The relay returns the request in the poll response. No inbound port is needed on the VDS.
3. The VDS connects to the provider over HTTPS. The provider replies to the VDS, which signs the result and sends it back to the relay for your app to retrieve.

For chat, the relay can read routing metadata. The prompt stays encrypted for the VDS and the model reply stays encrypted for your app. For checkout, the relay can read the order fields and the resulting checkout link.

</details>

1. **Your app signs** the operation, project, account, target node, request ID, expiry and input. For chat, it encrypts the prompt for the node first.
2. **Your VDS polls** GateByKey over HTTPS. It verifies the signature, checks the local policy and reserves the attempt in its SQLite journal. The relay cannot install a new policy on this node.
3. **Your VDS calls the provider** using the locally stored credential. It signs the reply and sends it back through the relay. Chat replies are encrypted for your app.

| Operation | What you control on the VDS | What the relay can read |
| --- | --- | --- |
| [AI chat](gate_connector/chat.example.json) | Provider, model IDs, maximum output tokens and call count | Routing metadata. The prompt and model reply stay encrypted. |
| [Stripe Checkout](gate_connector/stripe.example.json) | Amount per order, currencies, total per currency, return URLs and call count | Checkout order fields and the resulting link |
| [BetaTransfer](gate_connector/beta.example.json) | The same limits plus the approved callback URL and supported currency precision | Checkout order fields and the resulting link |

The model provider processes the prompt. The VDS holds the node key alongside encrypted credential files. A privileged VDS or hypervisor operator can access live secrets. Read the [trust model](SECURITY.md) before choosing a host.

## Try it locally

Run the tests without a GateByKey account, root access or provider keys. Use Linux with Git, Bash, Python 3.12+ and `venv`.

```sh
git clone https://github.com/anshin000/gatebykey-vds.git
cd gatebykey-vds
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r gate_connector/requirements-selfhost.txt
python -m unittest discover -s tests -v
bash setup.sh --plan
```

The tests use disposable identities and simulated providers. `--plan` prints the installation steps.

### Inspect a staged install without root

From the repository root on Linux, use a new destination each time. The parent
directory exists, but `--stage` creates `preview` itself and refuses to reuse it.

```sh
preview="$(mktemp -d)/preview"
bash setup.sh --stage "$preview"
ls "$preview/etc/systemd/system"
cat "$preview/etc/systemd/system/gatebykey.service"
cat "$preview/opt/gatebykey/guard.nft"
ls "$preview/opt/gatebykey/gate_connector"
ls -A "$preview/etc/gatebykey"
```

- Check the service's start command against the packaged node files, including
  `opt/gatebykey/gate_connector/node.py` and `selfhost.py`. Absolute paths in
  the unit refer to a future installation. The preview keeps them under `$preview`.
- Read `opt/gatebykey/guard.nft` as a template. Staging does not load firewall
  rules, change SSH or start any of the services or timers.
- Expect the last listing to be empty. Staging does not install dependencies,
  create a service account, generate a node identity or enroll the node.
  No live credentials are needed.

**Ready for a test server?** Follow the [Debian 13 installation guide](INSTALL.md). You'll need a dedicated machine, static networking and a recovery console that works without SSH. Confirming lockdown disables SSH.

## What happens when a payment times out?

Suppose your app may create ten checkout links, with a €20 limit per order and a €30 total. The [Stripe example](gate_connector/stripe.example.json) sets a €100 lifetime limit. In a disposable copy, change only `max_total_minor.EUR` from `10000` to `3000`. The relevant fields are now:

```json
{
  "currencies": ["EUR"],
  "max_calls": 10,
  "max_amount_minor": 2000,
  "max_total_minor": { "EUR": 3000 }
}
```

| Request | Node decision | Remaining EUR budget |
| --- | --- | --- |
| Order A for €19.90, provider response lost | Records `unknown` and keeps the reservation | €10.10 |
| Same order, same ID | Returns `duplicate_unknown` without another provider call | €10.10 |
| Order B for €19.90 | Rejects it before sending because it exceeds the total | €10.10 |

<details>
<summary>Reproduce the reservation offline</summary>

From the repository root with the connector dependencies installed, run this in Python.
It validates an in-memory policy with a temporary signer and exercises the local journal directly.
Stopping after reservation simulates losing the response. No provider is contacted.

```python
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from nacl.signing import SigningKey
from gate_connector import executor
from gate_connector.local_policy import check_profile

policy = json.loads(Path("gate_connector/stripe.example.json").read_text())
policy["max_total_minor"]["EUR"] = 3000
policy["signer"] = SigningKey.generate().verify_key.encode().hex()
check_profile(policy)

with TemporaryDirectory() as folder:
    path = Path(folder) / "journal.db"
    executor.initialize(path)
    with closing(sqlite3.connect(path)) as db:
        order = {"amount_minor": 1990, "currency": "EUR"}
        for request_id in ("order-A", "order-A", "order-B"):
            job = dict(id=request_id, account="example", operation=policy["operation"])
            status = executor._reserve(db, job, policy["max_calls"], order,
                                       policy["max_total_minor"])
            used, = db.execute("SELECT SUM(amount_minor) FROM operations").fetchone()
            print(request_id, status or "reserved", 3000 - used)
```

The last column is the remaining balance in cents. The second request reuses the first ID.

```text
order-A reserved 1010
order-A duplicate_unknown 1010
order-B quota_exhausted 1010
```

</details>

The budget counts **attempted checkout value** for the lifetime of the local grant. Creating a link does not confirm payment. A new ID means a new operation. [Reconcile an uncertain result](OPERATIONS.md#grants-orders-and-reconciliation) against provider records before authorizing a replacement.

## Operate and audit a node

| I want to… | Start here |
| --- | --- |
| Verify an archive and pair a server | [Release verification](OPERATIONS.md#verify-the-release) · [Install and pair](INSTALL.md) |
| Review the firewall and DNS policy | [Network guide](OPERATIONS.md#network-and-alerts) · [Rules](system/guard.nft) · [Live checks](system/netcheck.py) |
| Audit a provider | [JSON catalog](https://github.com/anshin000/gatebykey-providers/blob/main/CATALOG.md) · [Bundled snapshot](gate_connector/provider_data.py) · [Transport policy](gate_connector/provider_catalog.py) |
| Trace a signed request | [Polling](gate_connector/node.py) → [Authorization](gate_connector/secure.py) → [Policy](gate_connector/policy.py) → [Execution](gate_connector/executor.py) |
| Revoke a grant or investigate a timeout | [Reconciliation guide](OPERATIONS.md#grants-orders-and-reconciliation) · [Journal](gate_connector/ledger.py) |
| Back up, upgrade or recover a server | [Maintenance](OPERATIONS.md#backup-and-update) · [Restore](OPERATIONS.md#restore-to-a-clean-vds) · [Before live use](OPERATIONS.md#before-using-live-credentials) |

<details>
<summary><strong>Reproduce the package and firewall checks</strong></summary>

On a clean Debian 13 checkout, install Git, Python 3, `python3-nacl`, `coreutils`, ShellCheck, `nftables`, systemd and `openssh-client`. Run `bash tests/check-release.sh` to check the staged units, run the tests, build a ZIP, sign it with an ephemeral test key and compare its installed files with the checkout.

Run `bash tests/test_firewall.sh` on Linux with `iproute2`, `nftables`, `util-linux`, Python 3 and permission to create user and network namespaces. The test uses a mapped UID and two disposable network namespaces. It exercises IPv4 traffic without installing rules in the host namespace. The Python suite also checks IPv6 rule generation.

See the [GitHub Actions workflow](.github/workflows/debian.yml) and [lifecycle tests](tests/test_lifecycle.py).

</details>

This repository contains the installer and self-hosted node. The application SDK and hosted relay are separate. The dashboard bundle has a different layout. Keep the two installations separate.

[Apache 2.0](LICENSE) · [Report a security issue privately](SECURITY.md#reporting-a-vulnerability) · [GateByKey](https://gatebykey.com/)
