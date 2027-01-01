"""Bounded inline images for an explicitly enabled OpenAI chat grant."""

import base64

from .policy import require

MAX_IMAGE_BYTES = 20 * 1024
MAX_SIDE = 2048
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_START = b"\xff\xd8"
VISION_ORIGIN = "https://api.openai.com"


def _uint(data):
    return int.from_bytes(data, "big")


def _jpeg_size(data):
    offset = 2
    while offset + 4 <= len(data) and data[offset] == 255:
        marker = data[offset + 1]
        if marker == 255:
            offset += 1
            continue
        require(marker not in (0, 0xD8, 0xD9, 0xDA))
        size = _uint(data[offset + 2:offset + 4])
        require(2 <= size <= len(data) - offset - 2)
        if marker in (0xC0, 0xC1, 0xC2):
            require(size >= 11 and data[offset + 4] == 8)
            return _uint(data[offset + 7:offset + 9]), _uint(data[offset + 5:offset + 7])
        offset += size + 2
    raise ValueError("Invalid JPEG frame")


def image_type(data):
    require(type(data) is bytes and 24 <= len(data) <= MAX_IMAGE_BYTES)
    if data.startswith(PNG_SIGNATURE):
        require(data[8:16] == b"\x00\x00\x00\rIHDR" and data.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82"))
        width, height = _uint(data[16:20]), _uint(data[20:24])
        media_type = "image/png"
    else:
        require(data.startswith(JPEG_START) and data.endswith(b"\xff\xd9"))
        width, height = _jpeg_size(data)
        media_type = "image/jpeg"
    require(1 <= width <= MAX_SIDE and 1 <= height <= MAX_SIDE)
    return media_type


def attach_image(inputs, image):
    """Prepare the last user message on the application side, before sealing."""
    require(type(inputs) is dict and set(inputs) == {"model", "messages", "max_tokens"})
    messages = inputs["messages"]
    require(type(messages) is list and messages)
    question = messages[-1]
    require(type(question) is dict and set(question) == {"role", "content"})
    require(question["role"] == "user" and type(question["content"]) is str and question["content"].strip())
    url = f"data:{image_type(image)};base64," + base64.b64encode(image).decode("ascii")
    content = [{"type": "text", "text": question["content"]},
               {"type": "image_url", "image_url": {"url": url, "detail": "low"}}]
    return {**inputs, "messages": [*messages[:-1], {"role": "user", "content": content}]}


def check_vision_models(profile):
    require(profile.get("provider") == "openai" and profile["origin"] == VISION_ORIGIN)
    models = profile["vision_models"]
    require(type(models) is list and models and all(type(m) is str and m in profile["models"] for m in models))
    require(len(set(models)) == len(models))


def check_attachment(content, profile, model):
    require("vision_models" in profile)
    check_vision_models(profile)
    require(model in profile["vision_models"] and type(content) is list and len(content) == 2)
    text, image = content
    require(type(text) is dict and set(text) == {"type", "text"} and text["type"] == "text")
    require(type(text["text"]) is str and text["text"].strip())
    require(type(image) is dict and set(image) == {"type", "image_url"} and image["type"] == "image_url")
    attachment = image["image_url"]
    require(type(attachment) is dict and set(attachment) == {"url", "detail"} and attachment["detail"] == "low")
    url = attachment["url"]
    require(type(url) is str and len(url) <= 32 + 4 * ((MAX_IMAGE_BYTES + 2) // 3))
    prefix, sep, encoded = url.partition(",")
    require(sep and prefix in ("data:image/jpeg;base64", "data:image/png;base64"))
    binary = base64.b64decode(encoded, validate=True)
    require(base64.b64encode(binary).decode("ascii") == encoded)
    require(prefix == f"data:{image_type(binary)};base64")


def openai_vision_input(fields):
    payload = dict(fields)
    payload["max_completion_tokens"] = payload.pop("max_tokens")
    return payload
