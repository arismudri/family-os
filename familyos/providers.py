"""Bounded, structured AI requests. Provider replies have no tool authority."""

import base64
import json
import os
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_IMAGE = 4 * 1024 * 1024
MAX_RESPONSE = 256 * 1024


class ProviderError(Exception):
    def __init__(self, code, *, http_status=None):
        super().__init__(code)
        self.http_status = http_status


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def post_json(url, key, payload):
    request = Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=12) as response:
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ProviderError("RESPONSE_TOO_LARGE")
        return json.loads(raw)
    except HTTPError as error:
        with error:
            code = "RATE_LIMITED" if error.code == 429 else "PROVIDER_UNAVAILABLE"
            raise ProviderError(code, http_status=error.code) from None
    except (OSError, ValueError):
        raise ProviderError("PROVIDER_UNAVAILABLE") from None


class JSONProvider:
    def __init__(self, base_url, model, key, protocol="chat", transport=post_json, *, loopback=False):
        url = urlsplit(base_url)
        local = loopback and url.scheme == "http" and url.hostname in {"127.0.0.1", "::1"}
        if (not url.hostname or url.username or url.password or url.query or url.fragment
                or (url.scheme != "https" and not local) or protocol not in {"chat", "responses"}):
            raise ProviderError("PROVIDER_CONFIGURATION")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.key = key
        self.protocol = protocol
        self.transport = transport
        self.observe = None
        self.provider = url.hostname

    @classmethod
    def configured(cls, prefix):
        values = [os.getenv(f"{prefix}_{suffix}") for suffix in ("BASE_URL", "MODEL", "API_KEY")]
        if not all(values):
            return None
        return cls(*values, protocol=os.getenv(f"{prefix}_PROTOCOL", "chat"),
                   loopback=os.getenv("FAMILYOS_TEST_LOOPBACK") == "1")

    def extract(self, instructions, text, image=None):
        data_url = None
        if image is not None:
            image_type = mime_type(image)
            data_url = f"data:{image_type};base64,{base64.b64encode(image).decode('ascii')}"
        payload = {"model": self.model}
        try:
            if self.protocol == "chat":
                content = text
                if data_url:
                    content = [{"type": "text", "text": text},
                               {"type": "image_url", "image_url": {"url": data_url}}]
                payload["messages"] = [{"role": "system", "content": instructions},
                                       {"role": "user", "content": content}]
                payload["max_tokens"] = 4096
                result = self.transport(self.base_url + "/chat/completions", self.key, payload)
                self.record_usage(result, "prompt_tokens", "completion_tokens")
                raw = result["choices"][0]["message"]["content"]
            else:
                content = [{"type": "input_text", "text": text}]
                if data_url:
                    content.append({"type": "input_image", "image_url": data_url})
                payload.update(instructions=instructions, input=[{"role": "user", "content": content}],
                               max_output_tokens=4096, store=False)
                result = self.transport(self.base_url + "/responses", self.key, payload)
                self.record_usage(result, "input_tokens", "output_tokens")
                raw = "".join(part["text"] for output in result["output"] if output["type"] == "message"
                              for part in output["content"] if part["type"] == "output_text")
            if not isinstance(raw, str) or len(raw) > MAX_RESPONSE:
                raise ValueError
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError
            return parsed
        except (ValueError, KeyError, IndexError, TypeError, RecursionError):
            raise ProviderError("INVALID_EXTRACTION") from None

    def record_usage(self, result, input_key, output_key):
        if self.observe is None:
            return
        usage = result.get("usage") if isinstance(result, dict) else None
        usage = usage if isinstance(usage, dict) else {}
        counts = [usage.get(key) for key in (input_key, output_key)]
        counts = [value if type(value) is int and 0 <= value <= 10**9 else None for value in counts]
        self.observe(self.provider, self.model, *counts)


def mime_type(image):
    if not 0 < len(image) <= MAX_IMAGE:
        raise ProviderError("INVALID_IMAGE")
    if image.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if image.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    raise ProviderError("INVALID_IMAGE")
