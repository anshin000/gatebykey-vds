# Choose a provider on your VDS

This release also supports [ContentGenerator](../GENERATION.md) through a sealed, owner-operated exchange. The table lists profiles available to the standard Private chat and checkout paths. Core compiles reviewed transport rules off-node. A worker validates local grants, applies those rules and contacts the pinned provider. Catalog records never supply executable plugins.

[GateByKey Providers](https://github.com/anshin000/gatebykey-providers) maintains the public JSON records for the gateway and the VDS. This checkout includes the [rc.5 catalog snapshot](https://github.com/anshin000/gatebykey-providers/blob/1a07fffdd87f6ae42f51a4f1af92b1237cc340a0/CATALOG.md). The earlier [VDS rc.3 bundle](https://github.com/anshin000/gatebykey-vds/blob/v0.3.0-rc.3/docs/providers.md) predates Arka. The connector [checks the destination locally](../gate_connector/provider_catalog.py). A catalog change alone cannot enable a provider.

Use one account and one independent credential per destination. The application signs the account ID. The relay cannot supply a provider URL or change which account was signed. The connector checks the local policy and the sealed destination binding before it sends a request. New grants also bind limits and other policy fields. Authorize a fresh grant to change them.

| Provider ID | Operation | Approved API origin | Final path |
| --- | --- | --- | --- |
| [`arka`](https://github.com/anshin000/gatebykey-providers/blob/1a07fffdd87f6ae42f51a4f1af92b1237cc340a0/llm/arka/provider.json) | chat | https://api.builditomi.com | /v1/chat/completions |
| [`openai`](https://github.com/anshin000/gatebykey-providers/blob/v0.1.0-rc.4/llm/openai/provider.json) | chat | https://api.openai.com | /v1/chat/completions |
| [`arliai`](https://github.com/anshin000/gatebykey-providers/blob/v0.1.0-rc.4/llm/arliai/provider.json) | chat | https://api.arliai.com | /v1/chat/completions |
| [`deepseek`](https://github.com/anshin000/gatebykey-providers/blob/v0.1.0-rc.4/llm/deepseek/provider.json) | chat | https://api.deepseek.com | /chat/completions |
| [`minimax`](https://github.com/anshin000/gatebykey-providers/blob/v0.1.0-rc.4/llm/minimax/provider.json) | chat | https://api.minimax.io | /v1/chat/completions |
| [`zai`](https://github.com/anshin000/gatebykey-providers/blob/v0.1.0-rc.4/llm/zai/provider.json) | chat | https://api.z.ai | /api/coding/paas/v4/chat/completions |
| [`gemini`](https://github.com/anshin000/gatebykey-providers/blob/v0.1.0-rc.4/llm/gemini/provider.json) | chat | https://generativelanguage.googleapis.com | /v1beta/openai/chat/completions |
| [`groq`](https://github.com/anshin000/gatebykey-providers/blob/v0.1.0-rc.4/llm/groq/provider.json) | chat | https://api.groq.com | /openai/v1/chat/completions |
| [`mistral`](https://github.com/anshin000/gatebykey-providers/blob/v0.1.0-rc.4/llm/mistral/provider.json) | chat | https://api.mistral.ai | /v1/chat/completions |
| [`xai`](https://github.com/anshin000/gatebykey-providers/blob/v0.1.0-rc.4/llm/xai/provider.json) | chat | https://api.x.ai | /v1/chat/completions |
| [`stripe`](https://github.com/anshin000/gatebykey-providers/blob/v0.1.0-rc.4/payments/stripe/provider.json) | stripe.checkout | https://api.stripe.com | /v1/checkout/sessions |
| [`betatransfer`](https://github.com/anshin000/gatebykey-providers/blob/v0.1.0-rc.4/payments/betatransfer/provider.json) | betatransfer.checkout | Confirm with your merchant | /api/payment |

The connector tests these destinations with simulated responses. Gemini, Groq, Mistral, xAI, ArliAI and DeepSeek are experimental. Anthropic Messages is available through Cloud. A Private chat grant uses the chat completion protocol. Use a model that supports the exact message and token fields. Z.ai here uses the coding endpoint. OneCapital and NOWPayments records in the shared catalog do not enable VDS operations. Automatic Free and Connect enrollment remains scoped to OpenAI.

## BuildItOmi Arka 1.3 Max

The experimental Arka profile uses the existing OpenAI-compatible text adapter. Install a reviewed build containing the `arka` profile on the node first. Follow the [provider documentation](https://arka.builditomi.com/docs) to obtain a separate credential. Start from the chat example and set `provider` to `arka`, `origin` to `https://api.builditomi.com` and `models` to `["arka-1.3-max"]`. Set local `max_tokens` and `max_calls` limits. Approve only that origin on the VDS. Use a new account and grant, including if you previously imported a custom profile under this ID.

The connector supplies the path and forwards the approved `max_tokens` limit. This profile covers non-streaming text. The model's native media capabilities are outside this grant.

## Create a local grant

Follow [installation](../INSTALL.md) first. Use a fresh account and verify the node and application public keys independently. Adapt the [chat example](../gate_connector/chat.example.json) to your approved model. For example, a DeepSeek policy could look like this.

```json
{
  "provider": "deepseek",
  "operation": "chat",
  "origin": "https://api.deepseek.com",
  "models": ["replace-with-your-enabled-model"],
  "max_tokens": 128,
  "max_calls": 20
}
```

From the local console in `/opt/gatebykey`, supply a separately verified origin. Do not copy it blindly from a contributor or relay.

```sh
runuser -u gatebykey -- /usr/bin/python3 -EsB -m gate_connector.selfhost trust \
  ACCOUNT_UUID APP_PUBLIC /etc/gatebykey/policy.json --allow-origin https://api.deepseek.com
```

The command prompts for the provider credential locally or accepts a sealed import as described in the installation guide. Never put a secret in a policy file, shell argument or chat. Approve outbound addresses and review the firewall after changing grants. The catalog cannot change your firewall or open a port.

## Analyze an image in Private chat

With a connector that includes `gate_connector/vision.py`, create a fresh local chat grant with `provider` set to `openai`, `origin` set to `https://api.openai.com` and `vision_models` containing the image-capable model IDs allowed to receive images. Each ID must also appear in `models`. Keep the existing `max_calls` and `max_tokens` limits. Use an enabled Chat Completions model that accepts image input and `max_completion_tokens`. [OpenAI image input documentation](https://developers.openai.com/api/docs/guides/images-vision)

Use the Private application SDK and the independently verified node public key. Send one JPEG or PNG and a text question in the final user message. The image may be at most 20 KiB and 2,048 pixels per side. The entire input still has the 32 KiB JSON limit. The connector uses the provider’s low-detail option and returns one complete text answer. An attachment URL must be an inline `data:image/jpeg;base64,...` or `data:image/png;base64,...` URI. The file is never downloaded from a remote URL.

The dashboard SDK can send the structured input through its existing `submit` method. Prepare the input on the application host. Pass the verified VDS public key as `trusted_node`; use your existing application signing key, project token and unique request reference.

```python
from base64 import b64encode
from pathlib import Path

from gate_connector.selfhost import submit

with Path("image.png").open("rb") as file:
    image = file.read(20 * 1024 + 1)
if not 0 < len(image) <= 20 * 1024:
    raise ValueError("Use a PNG no larger than 20 KiB")

url = "data:image/png;base64," + b64encode(image).decode("ascii")
inputs = {
    "model": approved_model,
    "max_tokens": 128,
    "messages": [{"role": "user", "content": [
        {"type": "text", "text": "What is shown in this image?"},
        {"type": "image_url", "image_url": {"url": url, "detail": "low"}},
    ]}],
}
reply = submit(config, app_key, project_token, request_id, inputs, trusted_node=pinned_node)
```

For JPEG use `data:image/jpeg;base64,` with a JPEG file. The SDK encrypts the question and image on the application host for the verified VDS. The relay transports the ciphertext. The VDS decrypts it, checks the local grant, and sends the image to the model provider. The response is encrypted for the application. Model charges depend on input and output usage.

The Stripe checkout adapter pins [API version 2025-03-31.basil](https://docs.stripe.com/api/checkout/sessions/create?api-version=2025-03-31.basil) for its validated card-only form. The relay cannot supply this header. Changing the account default does not change this request. A non-success HTTP response logs only the status code and leaves the attempt pending for reconciliation.

For payments use the [Stripe](../gate_connector/stripe.example.json) or [BetaTransfer](../gate_connector/beta.example.json) example. Check the merchant, success, cancellation, callback and checkout origins. Configure per-order limits and a total budget per currency. The provider may receive order data. BetaTransfer uses legacy MD5 and a URL token. Never capture live request URLs. Confirm settlement separately.

## Independent catalog updates

The bundled [GateByKey Providers](https://github.com/anshin000/gatebykey-providers) snapshot works offline. There is no background installer. To authorize an additional compatible chat service, use a fresh account and specify its ID and exact origin. Append all four flags to the local trust command.

```sh
--catalog /etc/gatebykey/catalog.json \
--catalog-signature /etc/gatebykey/catalog.json.sig \
--catalog-key INDEPENDENTLY_VERIFIED_ED25519_PUBLIC_HEX \
--catalog-sha256 APPROVED_CATALOG_SHA256
```

The signing public key is independent of the node, app and VDS release keys. Check its provenance and the intended digest out of band. The detached signature covers the ASCII string `GateByKey/providers/v1`, one zero byte and the exact catalog bytes. The node verifies the signature, digest, restricted data schema and local origin. It stores only the chosen record with the grant. A downloaded record cannot override a built-in ID. New payment protocols require reviewed connector code. Do not enable this workflow if you have no independently verified key.

## Review a snapshot

[Reproduce a comparison with both tagged repositories](https://github.com/anshin000/gatebykey-providers/blob/main/docs/architecture.md#verify-the-bundled-catalog) or use the commands below from a trusted connector checkout. Use an independently verified digest.

```sh
python3 -IB tools/pin_catalog.py ../gatebykey-providers/catalog.json --sha256 APPROVED_CATALOG_SHA256
python3 -B -m unittest discover -s tests -v
```

Maintainers can add `--write` to prepare a reviewed source change. Never execute scripts from an untrusted provider checkout on a node. Publish connector changes through the [signed release process](../OPERATIONS.md).

## Missing a provider?

[Suggest any model or provider](https://github.com/anshin000/gatebykey-providers/issues/new?template=llm.yml) by entering its name in the issue title. You can also [vote on open requests](https://github.com/anshin000/gatebykey-providers/issues?q=is%3Aissue%20is%3Aopen%20label%3Allm) or [propose a payment integration](https://github.com/anshin000/gatebykey-providers/issues/new?template=provider.yml) with public API documentation.

To add a compatible chat record, see the [Mistral AI example](https://github.com/anshin000/gatebykey-providers/pull/4/files) and [catalog contribution guide](https://github.com/anshin000/gatebykey-providers/blob/main/CONTRIBUTING.md). Changes to signing, validation or the connector belong in [this repository](../CONTRIBUTING.md#provider-contributions).

## Existing installations

Old policies without `provider` retain their existing operation, locally approved destination and wire path. The historical account box may lack the new binding. Changing its policy file alone does not upgrade it. Revoke the grant after in-flight requests have settled, rotate the credential and enroll a fresh account. Preserve the journal and reconcile any previous uncertain orders. A new account starts with a new budget. Plan for previous usage before granting limits.
