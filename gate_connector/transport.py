"""Execute immutable Core plans. No paths, headers, templates or scripts from the caller."""

import json
import re
from urllib.parse import quote_plus, unquote, urlencode, urlsplit

from gate_connector.policy import require
from gate_connector.signing import betatransfer_sign
from .plan_data import PLANS


def key_names(plan):
    return (
        {"api_key", "api_secret"}
        if plan["auth"] == "ordered-signature"
        else {"api_key"}
    )


def authorize(plan, credentials, ref, fields, path):
    require(set(credentials) == key_names(plan))
    for value in credentials.values():
        require(
            type(value) is str
            and re.fullmatch(r"[\x21-\x7e]{12,768}", value)
            and not value.lower().startswith(
                ("sk-keyguard-", "sk-gatebykey-", "gbk-synthetic-")
            )
        )
    key = credentials["api_key"]
    if "key_pattern" in plan:
        require(re.fullmatch(plan["key_pattern"], key))
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        **plan.get("headers", {}),
    }
    forbidden = list(credentials.values())
    if plan.get("reference"):
        headers[plan["reference"]] = ref
    mode = plan["auth"]
    if mode == "ordered-signature":
        require("sign" not in fields and "?" not in path)
        signature = betatransfer_sign(fields, list(fields), credentials["api_secret"])
        fields = {**fields, "sign": signature}
        forbidden.extend([signature, quote_plus(key)])
        path += "?token=" + quote_plus(key)
    else:
        hdr, prefix = {
            "bearer": ("Authorization", "Bearer "),
            "token": ("X-Api-Token", ""),
            "key": ("x-api-key", ""),
        }[mode]
        headers[hdr] = prefix + key
    if plan["encoding"] == "form":
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        raw = urlencode(fields).encode()
    else:
        require(plan["encoding"] == "json")
        raw = json.dumps(
            fields,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode()
    return path, headers, raw, forbidden


def filtered(result, forbidden):
    text = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    for _ in range(3):
        require(
            not any(json.dumps(v, ensure_ascii=False)[1:-1] in text for v in forbidden)
        )
        text = unquote(text)
    return result


def render(plan, policy, body, ref):
    require(
        type(body) is dict
        and set(body) == {"amount_minor", "currency"} | set(plan["extra"])
    )
    amount = body["amount_minor"]
    require(
        type(amount) is int
        and 0 < amount <= policy["maximum"]
        and body["currency"] == policy["currency"]
    )
    parts = {
        "ref": ref,
        "minor": amount,
        "currency": body["currency"],
        "lower": body["currency"].lower(),
        "fixed": f"{amount // 100}.{amount % 100:02d}",
        **{k: policy[k] for k in ("success_url", "cancel_url", "callback_url")},
    }
    parts["decimal"] = parts["fixed"].rstrip("0").rstrip(".")
    for field, kind in plan["extra"].items():
        value = body[field]
        require(
            type(value) is str
            and value.isprintable()
            and value == value.strip()
            and value
        )
        if kind == "email":
            require(re.fullmatch(r"[^@\s]{1,120}@[^@\s]{1,120}", value))
            value = value.lower()
        elif kind == "identifier":
            require(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", value))
        elif kind == "date":
            require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value))
        else:
            require(kind == "text" and len(value) <= 80)
        parts[field] = value

    def fill(template):
        if type(template) is dict:
            return {k: fill(v) for k, v in template.items()}
        if type(template) is str and template.startswith("@"):
            return parts[template[1:]]
        return template

    return fill(plan["fields"])


def checkout_url(plan, reply, origin=None):
    if origin is None:
        require(str(reply.get("status")).lower() not in ("failed", "error"))
    else:
        require(reply.get("status") in ("open", "success", "pending"))
    target = next((reply[k] for k in plan["outputs"] if reply.get(k)), None)
    require(
        type(target) is str
        and 10 < len(target) <= 8192
        and re.fullmatch(r"https://[a-z0-9.-]+/[!-~]+", target)
        and "\\" not in target
    )
    if plan.get("checkout"):
        require(urlsplit(target).hostname == plan["checkout"])
    if origin:
        require(target.startswith(origin + "/"))
        suffix = target[len(origin) :]
        require(not suffix.startswith("//"))
        if plan.get("fragment") and "#" in suffix:
            match = re.fullmatch(
                r"/([cg])/pay/(cs_[a-zA-Z0-9_]+)#[a-zA-Z0-9%_+=.-]+", suffix
            )
            require(match is not None)
            if match[1] == "g" or "id" in reply:
                require(reply.get("id") == match[2])
        else:
            require(re.fullmatch(r"/[A-Za-z0-9_/-]+", suffix))
    return {"checkout_url": target}


def anthropic_messages(fields):
    instructions = []
    messages = []
    for msg in fields["messages"]:
        if msg["role"] == "system":
            require(not messages)
            instructions.append({"type": "text", "text": msg["content"]})
        else:
            messages.append(msg)
    require(messages and messages[0]["role"] == "user")
    request = {**fields, "messages": messages}
    if instructions:
        request["system"] = instructions
    return request


def anthropic_text(reply):
    require(reply["type"] == "message" and reply["role"] == "assistant")
    blocks = reply["content"]
    require(type(blocks) is list)
    text = []
    for block in blocks:
        require(type(block) is dict)
        if block.get("type") == "text":
            require(type(block.get("text")) is str)
            text.append(block["text"])
        else:
            require(block.get("type") in ("thinking", "redacted_thinking"))
    require(bool(text))
    return {
        "choices": [{"message": {"role": "assistant", "content": "".join(text)}}],
        "usage": {
            "prompt_tokens": reply["usage"]["input_tokens"],
            "completion_tokens": reply["usage"]["output_tokens"],
        },
    }


def send(code, model, maximum, keys, policy, body, ref, deadline, post):
    from gate_connector.policy import _chat, project_response
    from gate_connector.secure import encode

    plan = PLANS[code]
    if plan["kind"] == "chat":
        fields = _chat(encode(body).decode(), dict(models=[model], max_tokens=maximum))
        fields[plan["token_field"]] = fields.pop("max_tokens")
        if plan.get("format") == "anthropic-messages":
            fields = anthropic_messages(fields)
    else:
        require(plan["kind"] == "checkout")
        fields = render(plan, policy, body, ref)
    path, headers, raw, blocked = authorize(plan, keys, ref, fields, plan["path"])
    reply = post(plan["host"], path, headers, raw, deadline)
    if plan.get("format") == "anthropic-messages":
        reply = anthropic_text(reply)
    output = (
        project_response("chat", reply, {})
        if plan["kind"] == "chat"
        else checkout_url(plan, reply)
    )
    return filtered(output, blocked)
