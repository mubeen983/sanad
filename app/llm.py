"""Model access with automatic fallback.

Primary provider: OpenAI. Backup provider: Ollama (cloud at ollama.com, or a local Ollama server), reached through
its OpenAI-compatible API. When OpenAI fails with a quota, rate-limit, authentication or outage error, the provider
is marked unavailable for a cooldown period and requests go to Ollama instead.

Embeddings only come from OpenAI (the vector index is built with OpenAI's embedding model, and vectors from another
model would not be comparable). When embeddings are unavailable, `EmbeddingsUnavailable` is raised and callers fall
back to keyword search.
"""
from __future__ import annotations

import base64
import json
import threading
import time
from dataclasses import dataclass
from typing import Iterator

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    OpenAI,
    PermissionDeniedError,
    RateLimitError,
)

from . import config


class EmbeddingsUnavailable(Exception):
    """OpenAI embeddings cannot be used right now (quota, outage, missing key)."""


class AllProvidersFailed(Exception):
    """Every configured provider failed. The message is user-facing."""


@dataclass
class Provider:
    name: str  # "openai" | "ollama"
    label: str
    client: OpenAI
    chat_model: str | None  # None = use the requested model


_lock = threading.Lock()
_clients: dict[str, OpenAI] = {}
# provider name -> {"down_until": ts, "reason": str, "last_ok": ts}
_health: dict[str, dict] = {"openai": {"down_until": 0.0, "reason": None, "last_ok": None},
                            "ollama": {"down_until": 0.0, "reason": None, "last_ok": None}}


def reset() -> None:
    """Forget clients and provider health (used by tests and after changing configuration)."""
    with _lock:
        _clients.clear()
        for h in _health.values():
            h.update(down_until=0.0, reason=None, last_ok=None)


def _client(name: str) -> OpenAI | None:
    with _lock:
        if name in _clients:
            return _clients[name]
        if name == "openai":
            if not config.OPENAI_API_KEY:
                return None
            c = OpenAI(api_key=config.OPENAI_API_KEY, base_url=config.OPENAI_BASE_URL or None, timeout=120, max_retries=2)
        else:
            if not config.OLLAMA_API_KEY and "ollama.com" in config.OLLAMA_BASE_URL:
                return None
            c = OpenAI(api_key=config.OLLAMA_API_KEY or "ollama", base_url=config.OLLAMA_BASE_URL, timeout=180, max_retries=1)
        _clients[name] = c
        return c


def client() -> OpenAI:
    c = _client("openai")
    if c is None:
        raise RuntimeError("OPENAI_API_KEY is not set. Add it to the .env file.")
    return c


def _providers() -> list[Provider]:
    """Providers in the order to try. Healthy ones first; a provider in cooldown is still tried last."""
    out = []
    oa, ol = _client("openai"), _client("ollama")
    if oa:
        out.append(Provider("openai", "OpenAI", oa, None))
    if ol:
        out.append(Provider("ollama", "Ollama (backup)", ol, config.OLLAMA_MODEL))
    if config.FORCE_PROVIDER in ("openai", "ollama"):
        out = [p for p in out if p.name == config.FORCE_PROVIDER]
    now = time.time()
    healthy = [p for p in out if _health[p.name]["down_until"] <= now]
    cooling = [p for p in out if _health[p.name]["down_until"] > now]
    return healthy + cooling


def _is_fallback_error(exc: Exception) -> bool:
    if isinstance(exc, (RateLimitError, AuthenticationError, PermissionDeniedError, APIConnectionError, APITimeoutError)):
        return True
    if isinstance(exc, APIStatusError):
        return exc.status_code in (402, 404, 408, 429, 500, 502, 503, 504, 529) or "credit" in str(exc).lower()
    return False


def _is_quota(exc: Exception) -> bool:
    msg = str(exc).lower()
    return getattr(exc, "code", None) == "insufficient_quota" or "insufficient_quota" in msg or "exceeded your current quota" in msg


def _mark_down(name: str, exc: Exception) -> None:
    msg = str(exc)
    hard = isinstance(exc, (AuthenticationError, PermissionDeniedError)) or _is_quota(exc) or "credit" in msg.lower() \
        or (isinstance(exc, APIStatusError) and exc.status_code in (402, 404))
    cooldown = config.HARD_FAIL_COOLDOWN_S if hard else config.SOFT_FAIL_COOLDOWN_S
    with _lock:
        _health[name].update(down_until=time.time() + cooldown, reason=friendly_error(exc))


def _mark_ok(name: str) -> None:
    with _lock:
        _health[name].update(down_until=0.0, reason=None, last_ok=time.time())


def status() -> dict:
    """Provider health for the UI."""
    now = time.time()
    out = {}
    for name in ("openai", "ollama"):
        configured = _client(name) is not None
        h = _health[name]
        out[name] = {
            "configured": configured,
            "available": configured and h["down_until"] <= now,
            "reason": h["reason"] if h["down_until"] > now else None,
            "retry_in_s": max(0, round(h["down_until"] - now)),
        }
    out["active"] = "openai" if out["openai"]["available"] else ("ollama" if out["ollama"]["available"] else "none")
    out["embeddings"] = out["openai"]["available"]
    out["backup_model"] = config.OLLAMA_MODEL
    return out


def _is_reasoning(model: str) -> bool:
    return model.startswith(("gpt-5", "o1", "o3", "o4"))


def _chat_kwargs(provider: Provider, model: str, temperature: float, max_tokens: int) -> dict:
    if provider.name == "openai" and _is_reasoning(model):
        return {"max_completion_tokens": max_tokens + 2000, "reasoning_effort": "low"}
    return {"temperature": temperature, "max_tokens": max_tokens if provider.name == "openai" else max_tokens + 1500}


def _run(fn, what: str):
    """Call fn(provider) on each provider in turn until one succeeds."""
    errors = []
    providers = _providers()
    if not providers:
        raise AllProvidersFailed("No AI provider is configured. Add OPENAI_API_KEY (and optionally OLLAMA_API_KEY) to .env.")
    for p in providers:
        try:
            result = fn(p)
            _mark_ok(p.name)
            return result
        except Exception as exc:
            if not _is_fallback_error(exc):
                raise
            _mark_down(p.name, exc)
            errors.append(f"{p.label}: {friendly_error(exc)}")
    raise AllProvidersFailed(f"Could not {what}. " + " ".join(errors))


# ---------------------------------------------------------------- embeddings (OpenAI only)


def embed(texts: list[str], batch_size: int = 96) -> list[list[float]]:
    """Embed texts with OpenAI. Raises EmbeddingsUnavailable when OpenAI cannot be used."""
    c = _client("openai")
    if c is None or config.FORCE_PROVIDER == "ollama":
        raise EmbeddingsUnavailable("OpenAI is not configured.")
    if _health["openai"]["down_until"] > time.time():
        raise EmbeddingsUnavailable(_health["openai"]["reason"] or "OpenAI is temporarily unavailable.")
    out: list[list[float]] = []
    for i in range(0, len(texts), batch_size):
        batch = [t.strip()[:24000] or " " for t in texts[i : i + batch_size]]
        try:
            resp = c.embeddings.create(model=config.EMBEDDING_MODEL, input=batch)
        except Exception as exc:
            if _is_fallback_error(exc):
                _mark_down("openai", exc)
                raise EmbeddingsUnavailable(friendly_error(exc)) from exc
            raise
        out.extend(d.embedding for d in resp.data)
    _mark_ok("openai")
    return out


# ---------------------------------------------------------------- chat


def chat(messages: list[dict], model: str | None = None, temperature: float = 0.2, max_tokens: int = 1500) -> str:
    def call(p: Provider) -> str:
        m = p.chat_model or model or config.UTILITY_MODEL
        resp = p.client.chat.completions.create(model=m, messages=messages, **_chat_kwargs(p, m, temperature, max_tokens))
        return resp.choices[0].message.content or ""

    return _run(call, "generate a reply")


def _parse_json(raw: str) -> dict:
    raw = (raw or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        raw = raw[raw.find("{"):] if "{" in raw else raw
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        start, end = raw.find("{"), raw.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(raw[start : end + 1])
            except json.JSONDecodeError:
                pass
    return {}


def chat_json(messages: list[dict], model: str | None = None, temperature: float = 0.0, max_tokens: int = 1500) -> dict:
    def call(p: Provider) -> dict:
        m = p.chat_model or model or config.UTILITY_MODEL
        msgs = messages
        if p.name != "openai":  # make the JSON requirement explicit for other models
            msgs = messages + [{"role": "system", "content": "Respond with a single valid JSON object only."}]
        resp = p.client.chat.completions.create(
            model=m, messages=msgs, response_format={"type": "json_object"}, **_chat_kwargs(p, m, temperature, max_tokens)
        )
        return _parse_json(resp.choices[0].message.content or "{}")

    return _run(call, "generate a reply")


def chat_stream(messages: list[dict], model: str | None = None, temperature: float = 0.2, max_tokens: int = 1800,
                info: dict | None = None) -> Iterator[str]:
    """Stream tokens. Falls back to the next provider if a stream cannot be started.
    `info` (if given) receives {"provider", "model"} for the provider that answered."""
    errors = []
    providers = _providers()
    if not providers:
        raise AllProvidersFailed("No AI provider is configured. Add OPENAI_API_KEY to .env.")
    for p in providers:
        m = p.chat_model or model or config.CHAT_MODEL
        try:
            stream = p.client.chat.completions.create(model=m, messages=messages, stream=True,
                                                      **_chat_kwargs(p, m, temperature, max_tokens))
            iterator = iter(stream)
            first = None
            for event in iterator:  # read until the first content token so errors surface before we commit
                if event.choices and event.choices[0].delta and event.choices[0].delta.content:
                    first = event.choices[0].delta.content
                    break
        except Exception as exc:
            if not _is_fallback_error(exc):
                raise
            _mark_down(p.name, exc)
            errors.append(f"{p.label}: {friendly_error(exc)}")
            continue
        _mark_ok(p.name)
        if info is not None:
            info.update(provider=p.name, model=m, label=p.label)
        if first:
            yield first
        for event in iterator:
            if event.choices and event.choices[0].delta and event.choices[0].delta.content:
                yield event.choices[0].delta.content
        return
    raise AllProvidersFailed("Could not generate an answer. " + " ".join(errors))


# ---------------------------------------------------------------- OCR


def ocr_image(image_bytes: bytes, mime: str = "image/png") -> str:
    """Transcribe the text in an image (scanned page, photo of a document)."""
    b64 = base64.b64encode(image_bytes).decode()
    messages = [
        {"role": "system", "content": "You are an OCR engine. Transcribe ALL readable text in the image exactly, "
         "preserving the original language and script (English, Urdu, etc.) and reading order. "
         "Render tables as Markdown tables. Output only the transcription. If there is no readable text, output nothing."},
        {"role": "user", "content": [{"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]},
    ]

    def call(p: Provider) -> str:
        if p.name != "openai" and not config.OLLAMA_VISION_MODEL:
            raise AllProvidersFailed("the backup provider has no vision model configured (OLLAMA_VISION_MODEL)")
        m = config.VISION_MODEL if p.name == "openai" else config.OLLAMA_VISION_MODEL
        resp = p.client.chat.completions.create(model=m, temperature=0, max_tokens=3000, messages=messages)
        return (resp.choices[0].message.content or "").strip()

    return _run(call, "read text from the image")


def friendly_error(exc: Exception) -> str:
    """Turn an API exception into a message suitable for the UI."""
    text = _friendly(exc)
    return text[:1].upper() + text[1:]


def _friendly(exc: Exception) -> str:
    msg = str(exc)
    if isinstance(exc, AllProvidersFailed):
        return msg
    if "credit" in msg.lower() and "ollama" in msg.lower():
        return "the Ollama account has no usage credits left."
    if isinstance(exc, RateLimitError):
        if _is_quota(exc):
            return "the OpenAI account has run out of credit (quota exceeded)."
        return "too many requests right now (rate limit)."
    if isinstance(exc, AuthenticationError):
        return "the API key was rejected."
    if isinstance(exc, (APIConnectionError, APITimeoutError)):
        return "the service could not be reached."
    if isinstance(exc, APIStatusError) and exc.status_code == 404:
        return "the model was not found."
    if isinstance(exc, APIError):
        return f"the service returned an error: {getattr(exc, 'message', msg)[:200]}"
    return msg or exc.__class__.__name__
