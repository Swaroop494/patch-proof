"""Chat client for any OpenAI-compatible API, with a disk cache, a rate limit and bounded retries."""

import hashlib
import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx

from . import config


class ModelError(RuntimeError):
    """The model could not be used: bad key, quota, outage or an unusable reply."""


@dataclass(frozen=True)
class Reply:
    text: str
    prompt_tokens: int
    completion_tokens: int
    duration_ms: int
    cached: bool


class Model(Protocol):
    name: str

    def chat(self, messages: list[dict], salt: str = "") -> Reply: ...


class ApiModel:
    """`salt` separates otherwise identical requests, so that a repeated trial is not served from the cache."""

    def __init__(self, name: str = config.MODEL, cache: Path | None = None) -> None:
        self.name = name
        self._cache = cache or config.DATA / "llm-cache"
        self._cache.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._next_slot = 0.0
        self._http = httpx.Client(timeout=httpx.Timeout(300, connect=15))

    def chat(self, messages: list[dict], salt: str = "") -> Reply:
        body = {"model": self.name, "messages": messages, "temperature": 0.2, "max_tokens": 16_000}
        key = hashlib.sha256(json.dumps([config.BASE_URL, body, salt], sort_keys=True).encode()).hexdigest()
        path = self._cache / f"{key}.json"
        if path.exists():
            return Reply(**{**json.loads(path.read_text("utf-8")), "cached": True})
        reply = self._request(body)
        temporary = path.with_suffix(f".{threading.get_ident()}.tmp")
        temporary.write_text(json.dumps(reply.__dict__), "utf-8")
        temporary.replace(path)
        return reply

    def _wait_for_slot(self) -> None:
        with self._lock:
            slot = max(time.monotonic(), self._next_slot)
            self._next_slot = slot + 60 / config.RPM
        time.sleep(max(0.0, slot - time.monotonic()))

    def _request(self, body: dict) -> Reply:
        if not config.API_KEY:
            raise ModelError("No API key. Set PATCHPROOF_API_KEY in .env")
        problem = ""
        for attempt in range(5):
            if attempt:
                time.sleep(min(60, 4 * 2**attempt))
            self._wait_for_slot()
            started = time.monotonic()
            try:
                response = self._http.post(
                    f"{config.BASE_URL}/chat/completions",
                    json=body,
                    headers={"Authorization": f"Bearer {config.API_KEY}"},
                )
            except httpx.TransportError as error:
                problem = type(error).__name__
                continue
            if response.status_code == 429 or response.status_code >= 500:
                problem = f"HTTP {response.status_code}"
                continue
            if response.is_error:
                raise ModelError(f"Model API answered HTTP {response.status_code}: {response.text[:200]}")
            try:
                data = response.json()
                text = data["choices"][0]["message"].get("content") or ""
            except (ValueError, KeyError, IndexError):
                problem = "malformed response"
                continue
            text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
            if not text:
                problem = "empty reply"
                continue
            usage = data.get("usage") or {}
            return Reply(
                text,
                usage.get("prompt_tokens", 0),
                usage.get("completion_tokens", 0),
                round((time.monotonic() - started) * 1000),
                False,
            )
        raise ModelError(f"Model API failed after 5 tries: {problem}")


class ScriptedModel:
    """Plays back fixed replies. For tests and for the demo without a key."""

    name = "scripted"

    def __init__(self, replies: list[str]) -> None:
        self._replies = iter(replies)
        self.requests: list[list[dict]] = []

    def chat(self, messages: list[dict], salt: str = "") -> Reply:
        self.requests.append(messages)
        try:
            return Reply(next(self._replies), 0, 0, 0, False)
        except StopIteration:
            raise ModelError("The script has no more replies") from None


def parse_json(text: str) -> dict:
    """The first JSON object in a reply, with or without prose or a code fence around it."""
    decoder = json.JSONDecoder(strict=False)
    for match in re.finditer(r"\{", text):
        try:
            value, _ = decoder.raw_decode(text, match.start())
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("The reply holds no JSON object")


def untrusted(kind: str, content: str) -> str:
    """Fence off data. The tag holds a hash of the content, so the content cannot contain its own closing tag."""
    tag = f"untrusted-{hashlib.sha256(content.encode()).hexdigest()[:12]}"
    return f'<{tag} kind="{kind}">\n{content}\n</{tag}>'
