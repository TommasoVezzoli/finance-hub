"""LLM provider layer for the AI advisor.

Two drivers behind one streaming interface:

- ``OpenAICompatDriver`` — a single httpx-based chat-completions driver that covers
  Groq, Gemini, Mistral, OpenRouter and Ollama (they all expose OpenAI-compatible APIs).
- ``AnthropicDriver`` — the official ``anthropic`` SDK (native Messages API, adaptive
  thinking), NOT the OpenAI-compatible path.

The advisor agent speaks one canonical format (OpenAI chat-completions style messages
and tool definitions); each driver converts as needed.

Driver contract: ``stream(messages, tools)`` is an async generator yielding
``{"type": "delta", "text": str}`` events followed by exactly one
``{"type": "message", "content": str, "tool_calls": [{"id", "name", "arguments"}], "raw": ...}``.
``arguments`` is a JSON string; ``raw`` is driver-private state that must be carried
back on the assistant message (key ``_raw``) when continuing a tool loop.
"""

import json
import logging
from collections.abc import AsyncIterator

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

# provider -> (base_url, default_model). OpenRouter has no sensible default model.
OPENAI_COMPAT_PROVIDERS: dict[str, tuple[str, str | None]] = {
    "groq": ("https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash"),
    "mistral": ("https://api.mistral.ai/v1", "mistral-large-latest"),
    "openrouter": ("https://openrouter.ai/api/v1", None),
    "ollama": ("http://localhost:11434/v1", "qwen3"),
}

ANTHROPIC_DEFAULT_MODEL = "claude-opus-4-8"


class LLMError(RuntimeError):
    pass


class LLMRateLimitedError(LLMError):
    """Provider returned HTTP 429 — same philosophy as the bank connectors'
    RateLimitedError: not a failure, just 'try again in a minute'."""


class LLMNotConfiguredError(LLMError):
    pass


class OpenAICompatDriver:
    """Streaming chat-completions driver for any OpenAI-compatible endpoint."""

    def __init__(self, base_url: str, model: str, api_key: str | None):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key

    async def stream(self, messages: list[dict], tools: list[dict]) -> AsyncIterator[dict]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload: dict = {"model": self.model, "messages": messages, "stream": True}
        if tools:
            payload["tools"] = [
                {"type": "function", "function": t} for t in tools
            ]

        content_parts: list[str] = []
        # index -> partial tool call; arguments arrive as string fragments
        calls: dict[int, dict] = {}

        async with httpx.AsyncClient(timeout=120) as client:
            async with client.stream(
                "POST", f"{self.base_url}/chat/completions", json=payload, headers=headers
            ) as resp:
                if resp.status_code == 429:
                    raise LLMRateLimitedError("provider rate limit hit")
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode(errors="replace")
                    raise LLMError(f"LLM request failed ({resp.status_code}): {body[:500]}")
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data or data == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    if delta.get("content"):
                        content_parts.append(delta["content"])
                        yield {"type": "delta", "text": delta["content"]}
                    for tc in delta.get("tool_calls") or []:
                        idx = tc.get("index", 0)
                        slot = calls.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["name"] += fn["name"]
                        if fn.get("arguments"):
                            slot["arguments"] += fn["arguments"]

        tool_calls = [calls[i] for i in sorted(calls)]
        for i, call in enumerate(tool_calls):
            call["id"] = call["id"] or f"call_{i}"
        yield {
            "type": "message",
            "content": "".join(content_parts),
            "tool_calls": tool_calls,
            "raw": None,
        }


class AnthropicDriver:
    """Claude via the official anthropic SDK with native tools and adaptive thinking.

    No temperature/top_p: removed on claude-opus-4-8 (they 400)."""

    def __init__(self, model: str = ANTHROPIC_DEFAULT_MODEL):
        self.model = model

    async def stream(self, messages: list[dict], tools: list[dict]) -> AsyncIterator[dict]:
        import anthropic  # imported lazily: optional provider

        system, anthropic_messages = self._convert_messages(messages)
        anthropic_tools = [
            {"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
            for t in tools
        ]
        client = anthropic.AsyncAnthropic()  # reads ANTHROPIC_API_KEY itself
        try:
            async with client.messages.stream(
                model=self.model,
                max_tokens=16000,
                thinking={"type": "adaptive"},
                system=system,
                messages=anthropic_messages,
                tools=anthropic_tools,
            ) as stream:
                async for text in stream.text_stream:
                    yield {"type": "delta", "text": text}
                final = await stream.get_final_message()
        except anthropic.RateLimitError as exc:
            raise LLMRateLimitedError(str(exc)) from exc
        except anthropic.APIError as exc:
            raise LLMError(str(exc)) from exc

        content = "".join(b.text for b in final.content if b.type == "text")
        tool_calls = [
            {"id": b.id, "name": b.name, "arguments": json.dumps(b.input)}
            for b in final.content
            if b.type == "tool_use"
        ]
        # raw content blocks (incl. thinking signatures) must be echoed back verbatim
        # on the next round of the tool loop.
        yield {"type": "message", "content": content, "tool_calls": tool_calls, "raw": final.content}

    @staticmethod
    def _convert_messages(messages: list[dict]) -> tuple[str, list[dict]]:
        system = ""
        out: list[dict] = []
        for msg in messages:
            role, content = msg["role"], msg.get("content") or ""
            if role == "system":
                if not out and not system:
                    system = content
                else:
                    # mid-conversation context (e.g. today's date) -> plain user turn;
                    # consecutive user messages are merged into one turn by the API
                    out.append({"role": "user", "content": [{"type": "text", "text": content}]})
            elif role == "user":
                out.append({"role": "user", "content": [{"type": "text", "text": content}]})
            elif role == "assistant":
                if msg.get("_raw") is not None:
                    out.append({"role": "assistant", "content": msg["_raw"]})
                    continue
                blocks: list[dict] = []
                if content:
                    blocks.append({"type": "text", "text": content})
                for call in msg.get("tool_calls") or []:
                    fn = call.get("function", call)
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    blocks.append(
                        {"type": "tool_use", "id": call["id"], "name": fn["name"], "input": args}
                    )
                if blocks:
                    out.append({"role": "assistant", "content": blocks})
            elif role == "tool":
                result_block = {
                    "type": "tool_result",
                    "tool_use_id": msg["tool_call_id"],
                    "content": content,
                }
                # tool results for one assistant turn must share a single user message
                if out and out[-1]["role"] == "user" and any(
                    b.get("type") == "tool_result" for b in out[-1]["content"]
                ):
                    out[-1]["content"].append(result_block)
                else:
                    out.append({"role": "user", "content": [result_block]})
        return system, out


def get_driver():
    """Build the configured driver. Raises LLMNotConfiguredError when unusable."""
    provider = settings.advisor_provider.lower()
    if provider == "anthropic":
        import os

        if not (os.environ.get("ANTHROPIC_API_KEY") or settings.advisor_api_key):
            raise LLMNotConfiguredError("ANTHROPIC_API_KEY is not set")
        if settings.advisor_api_key and not os.environ.get("ANTHROPIC_API_KEY"):
            os.environ["ANTHROPIC_API_KEY"] = settings.advisor_api_key
        return AnthropicDriver(model=settings.advisor_model or ANTHROPIC_DEFAULT_MODEL)

    if provider not in OPENAI_COMPAT_PROVIDERS:
        raise LLMNotConfiguredError(f"unknown ADVISOR_PROVIDER '{provider}'")
    base_url, default_model = OPENAI_COMPAT_PROVIDERS[provider]
    model = settings.advisor_model or default_model
    if not model:
        raise LLMNotConfiguredError(f"ADVISOR_MODEL must be set for provider '{provider}'")
    if provider != "ollama" and not settings.advisor_api_key:
        raise LLMNotConfiguredError(f"ADVISOR_API_KEY is not set (provider '{provider}')")
    return OpenAICompatDriver(
        base_url=settings.advisor_base_url or base_url,
        model=model,
        api_key=settings.advisor_api_key,
    )


def provider_status() -> dict:
    """Provider/model + whether a key is present, for the UI setup card."""
    provider = settings.advisor_provider.lower()
    try:
        driver = get_driver()
        return {"provider": provider, "model": driver.model, "configured": True}
    except LLMNotConfiguredError as exc:
        _, default_model = OPENAI_COMPAT_PROVIDERS.get(provider, (None, None))
        model = settings.advisor_model or default_model or (
            ANTHROPIC_DEFAULT_MODEL if provider == "anthropic" else None
        )
        return {"provider": provider, "model": model, "configured": False, "reason": str(exc)}
