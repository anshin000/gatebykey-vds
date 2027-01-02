# GateByKey Q&A

[Русский](FAQ.ru.md) · [Ask a question](https://github.com/anshin000/gatebykey-vds/issues/new?template=question.yml) · [Answer an open question](https://github.com/anshin000/gatebykey-vds/issues?q=is%3Aissue%20is%3Aopen%20label%3Aquestion) · [Improve this page](https://github.com/anshin000/gatebykey-vds/edit/main/FAQ.md)

**Found a possible vulnerability or an exposed key?** Keep it out of public issues and pull requests. [Report it privately](https://github.com/anshin000/gatebykey-vds/security/advisories/new) and follow the [security policy](SECURITY.md#reporting-a-vulnerability). Use synthetic examples only.

[Getting started](#getting-started) · [Security](#security) · [Providers](#providers) · [Payments](#payments) · [Recovery](#recovery) · [Contributing](#contributing)

## Getting started

### Can I try GateByKey without a server or a key?

Yes. [The simulator](CLOUD.md) returns the fixed string `GBK_CLOUD_TEST_OK`. Use a disposable project and synthetic input. A successful check confirms the simulator connection. It tells you nothing about a live model’s answer or a real payment. The [offline policy demo](examples/agent-policy/README.md) shows a local approval and a refusal without a GateByKey account.

### What do I need for a real request and who pays?

[Cloud Free](INTEGRATIONS.md) supports customer credentials without a VDS. Its worker can decrypt the credential. [OpenAI WIF](WIF.md) uses short-lived access tokens. The provider bills your own project.

[GateByKey Free](FREE.md) connects a supported Python app to OpenAI text chat through your own VDS. You pay for your server and provider usage. [Connect](CONNECT.md) covers an existing rental or Studio node. Check [current pricing](https://gatebykey.com/pricing/) before renting. A setup probe against a real model can incur charges.

### Which keys should I give an AI agent?

Keep the provider key on the VDS. The [MCP chat tool](integrations/mcp/README.md) takes a prompt. Configure the model and limits outside the agent. The tool has no payment operation or provider-key argument. An agent with independent access to your shell, files or screen may still see secrets. Keep those permissions separate and use the [isolated migration workflow](integrations/migrate/README.md) when moving an existing app.

## Security

The following answers describe **sealed chat on an independently verified VDS**. A local grant records which app may use an account, for which operation and under which limits. The [standard gateway and checkout paths](https://github.com/anshin000/gatebykey-providers#how-providers-and-vds-work-together) have different visibility. In standard mode the trusted gateway handles the provider credential and can process chat text.

### What if an attacker takes over the relay?

With the correct node key pinned, the app encrypts the prompt for that node. The node checks the signed request, calls the approved provider and encrypts the reply for the app. A relay compromise alone does not reveal the provider key, prompt or reply. The relay can observe routing metadata, timing and sizes, delay jobs or drop traffic. A valid signed job may still run. The model provider processes the plaintext prompt.

Verify the node and app public keys independently before trusting them. See the [request format](gate_connector/secure.py) and the [account and route substitution tests](tests/test_provider_catalog.py).

### What if an employee’s laptop or my backend is compromised?

Someone who can sign as the app can spend the remaining allowance on permitted operations. An attacker controlling the backend can also see the text the app sends and receives. Keeping the provider key on the VDS limits what the attacker can take elsewhere.

For a departure or suspected compromise, remove the person’s access, stop the affected connector before changing local grants, revoke the affected permissions in the project and on the node, and rotate exposed credentials. Review in-flight requests. Follow the [revocation procedure](OPERATIONS.md#grants-orders-and-reconciliation) before restarting.

### Can a leaked key still cost me money?

Yes. A leaked **provider key** can be used directly outside GateByKey. Rotate it at the provider immediately and review usage. An **app signing key** can authorize requests within its grants. Revoke those grants and replace the signer if compromised.

The [example chat grant](gate_connector/chat.example.json) allows 20 attempts and at most 128 requested output tokens per call. Asking for 129 fails before dispatch and does not use a call. Those settings do not cap input costs or fix a currency amount. Use provider-side restrictions and independent alerts. See [quota tests](tests/test_controls.py) and [OpenAI key safety](https://help.openai.com/en/articles/5112595-best-practices-for-api-key-safety).

### Can I cap spending on one application key?

Yes. The [optional VDS budget](OPERATIONS.md#usd-budgets) covers a single request, rolling 24 hours, rolling 30 days or the life of the key on one node. All grants for the same application signer share those caps. Text chat uses your configured rates and the provider’s token counts. The provider’s invoice can differ. Keep independent provider controls in place.

### Can I see denied requests?

The [VDS rejection log](OPERATIONS.md#rejected-requests) gives a reason for each refusal. It omits prompts, keys, IDs and exception text. A rejection before dispatch leaves the call allowance intact. An uncertain provider result keeps the reservation. See [offline tests](tests/test_denial_log.py).

### Is the VDS unreachable once I close the ports?

The connector polls over outbound HTTPS. After [lockdown](INSTALL.md#6-run-a-three-minute-firewall-trial), the [firewall](system/guard.nft) drops unsolicited inbound connections. It allows loopback, replies and necessary IPv6 discovery. Setup and pairing happen earlier. Keep the hosting console secure, patch the host and verify the rules after reboot. The outbound restrictions apply to the connector user.

### What if someone controls the VDS or its hypervisor?

Assume live credentials and plaintext may be exposed. The default encrypted files and the node key live on the same machine. [Optional OpenBao Transit](OPENBAO.md) adds a storage layer when its keys are managed separately. The running connector still needs access. Isolate a compromised host, rotate credentials from a trusted device and rebuild on a clean system.

### Will I know immediately if something goes wrong?

Detection depends on monitoring. The node records events such as `budget_exhausted` and `GBK_FIREWALL_DRIFT`. Forward alerts independently and monitor provider activity. A permitted request made with stolen app access may look ordinary. [Event guide](OPERATIONS.md#what-to-check-when-an-event-appears)

### Does a change of IP address break the connection?

Separate the app’s address from the provider’s. [Free registration](FREE.md) uses the application’s public egress IP. Check that address if you move the app. For the VDS’s **outbound** connections, [approved hostnames](INSTALL.md#5-approve-outbound-destinations) can follow DNS changes. Manual IP pins need an operator update. A stale pin can interrupt service.

## Providers

### If my app can call OpenAI and ArliAI, does ArliAI receive my internal key?

No. In the VDS flow the connector authenticates to each provider with that account’s credential. Give each destination a different key. ArliAI receives the input you send to it and can retain it. If you put a secret in a prompt, that secret goes to the model provider. [Account isolation tests](tests/test_provider_catalog.py)

### Can a community pull request redirect my existing key?

Merging a JSON record does not update a running node. The connector checks a reviewed snapshot and the owner approves a destination. New grants bind the credential to the provider, origin and signer. Older unbound grants need re-enrollment and rotation for that protection. Review [catalog checks](gate_connector/provider_catalog.py) and the [provider guide](docs/providers.md).

### How do I request a model or payment provider?

[Suggest an LLM](https://github.com/anshin000/gatebykey-providers/issues/new?template=llm.yml) or [a payment service](https://github.com/anshin000/gatebykey-providers/issues/new?template=payment.yml) by name. Add a 👍 to an [existing request](https://github.com/anshin000/gatebykey-providers/issues?q=is%3Aissue%20is%3Aopen%20label%3Allm%2Cprovider-request). A new model on an existing endpoint may only need a policy change. Check [supported operations](docs/providers.md) before assuming a listed service is available on your VDS.

## Payments

### Can the relay change a €20 order to €200? Is the order encrypted like chat?

The gateway sees checkout fields. The node verifies the signed order and the local policy before dispatch. Changing a signed amount invalidates approval. Even with a valid signature, the [example Stripe policy](gate_connector/stripe.example.json) rejects €20.01 because its per-order limit is €20. Its €100 cumulative allowance counts reserved checkout attempts in EUR, including uncertain ones. [Order checks](gate_connector/policy.py) · [Budget tests](tests/test_lifecycle.py)

### Does a checkout link mean I can ship the order?

No. A link starts checkout. Confirm the provider’s payment status independently and match the order, amount and currency before fulfillment. Handle duplicate notifications once. For Stripe, follow the [Checkout fulfillment guide](https://docs.stripe.com/checkout/fulfillment).

### What if the connection drops after I submit a payment?

Treat `provider_result_unknown` as unresolved. Keep the original order ID and journal. Check the provider’s records before retrying or issuing a new order. The node reserves an attempt before dispatch. A new ID can create a second operation. [Reconciliation procedure](OPERATIONS.md#grants-orders-and-reconciliation) · [Lost-reply tests](tests/test_lifecycle.py)

## Recovery

### Can I switch to a backup VDS during an outage?

Yes, after a controlled restore. Sealed chat needs the approved node. Keep the backup and recovery key separate. An older copy can restore revoked permissions and miss recent payments. Keep the restored node on hold, reconcile the entire gap against provider records and check the grants before resuming. Never run two nodes with the same identity. [Restore guide](OPERATIONS.md#restore-to-a-clean-vds) · [Recovery tests](tests/test_maintenance.py)

## Contributing

### Can I contribute a question without writing code?

Yes. [Ask a question](https://github.com/anshin000/gatebykey-vds/issues/new?template=question.yml) in your own words, [answer an open question](https://github.com/anshin000/gatebykey-vds/issues?q=is%3Aissue%20is%3Aopen%20label%3Aquestion) in a comment or [edit this page](https://github.com/anshin000/gatebykey-vds/edit/main/FAQ.md) and open a pull request. One language is enough. A question alone is useful.

For an answer, name the mode, explain one concrete example, state what remains the owner’s responsibility and link a public source or test. Follow the [contribution guide](CONTRIBUTING.md#community-qa). Keep real keys, prompts, order details, logs and screenshots private.
