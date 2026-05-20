"""
Universal API Adapter for OpenAI-compatible providers.

Provider auto-detection by model name prefix:
  gpt-*        → OpenAI       (OPENAI_API_KEY)
  deepseek-*   → DeepSeek     (DEEPSEEK_API_KEY)
  *            → DashScope    (DASHSCOPE_API_KEY)

API keys are read from environment variables, a JSON .env file, or
shared.config as a last fallback:
  {"OPENAI_API_KEY": "...", "DEEPSEEK_API_KEY": "...", "DASHSCOPE_API_KEY": "..."}

Quick start
----------
Single-turn, sync (scripts / Flask handlers):
    from shared.api_adapter import complete_sync
    reply = complete_sync([{"role": "user", "content": "What is qi?"}])

Sync streaming (background threads — no event loop required):
    from shared.api_adapter import stream_sync
    for chunk in stream_sync(messages):
        print(chunk, end="", flush=True)

Multi-turn session (async):
    from shared.api_adapter import Config, Session
    s = Session(Config(model="deepseek-chat", system="You are a TCM expert."))
    reply  = await s.ask("What is qi?")
    reply2 = await s.ask("And yin-yang?")

    async for chunk in s.ask_stream("Explain the five elements"):
        print(chunk, end="", flush=True)

Custom client (explicit key / base_url):
    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key="sk-...", base_url="https://api.deepseek.com")
    s = Session(Config(), client=client)
"""

import asyncio
import copy
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncGenerator, Generator

import httpx
from openai import AsyncOpenAI, OpenAI

from shared.config import LLM_MODEL as _DEFAULT_MODEL

logger = logging.getLogger(__name__)

# Shared async HTTP client — reused across all async calls for connection pooling.
_async_http = httpx.AsyncClient(
    limits=httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=60),
    timeout=60.0,
)

# ── provider resolution ────────────────────────────────────────────────────────

def _load_env_file() -> dict:
    path = Path(".env")
    if path.exists():
        try:
            with path.open() as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _resolve_provider(model: str, env: dict) -> tuple[str | None, str]:
    """Return (base_url, api_key) for the given model name."""
    if model.startswith("gpt"):
        base_url = None
        api_key = os.environ.get("OPENAI_API_KEY") or env.get("OPENAI_API_KEY", "")
    elif model.startswith("deepseek"):
        base_url = "https://api.deepseek.com"
        api_key = os.environ.get("DEEPSEEK_API_KEY") or env.get("DEEPSEEK_API_KEY", "")
        if not api_key:
            try:
                from shared.config import DEEPSEEK_API_KEY
                api_key = DEEPSEEK_API_KEY or ""
            except ImportError:
                pass
    else:
        base_url = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
        api_key = os.environ.get("DASHSCOPE_API_KEY") or env.get("DASHSCOPE_API_KEY", "")

    return base_url, api_key


def make_client(model: str = _DEFAULT_MODEL) -> AsyncOpenAI:
    """Build an async client for the given model's provider."""
    env = _load_env_file()
    base_url, api_key = _resolve_provider(model, env)
    if not api_key:
        raise ValueError(
            f"No API key found for model '{model}'. "
            "Set OPENAI_API_KEY / DEEPSEEK_API_KEY / DASHSCOPE_API_KEY."
        )
    return AsyncOpenAI(api_key=api_key, base_url=base_url, http_client=_async_http)


def make_sync_client(model: str = _DEFAULT_MODEL) -> OpenAI:
    """
    Build a synchronous client for the given model's provider.
    Use this when you need a raw sync client (e.g. to pass to third-party libs).
    For streaming in background threads, prefer stream_sync().
    """
    env = _load_env_file()
    base_url, api_key = _resolve_provider(model, env)
    if not api_key:
        raise ValueError(
            f"No API key found for model '{model}'. "
            "Set OPENAI_API_KEY / DEEPSEEK_API_KEY / DASHSCOPE_API_KEY."
        )
    return OpenAI(api_key=api_key, base_url=base_url)


# ── core async primitive ───────────────────────────────────────────────────────

async def complete(
    messages: list[dict],
    model: str = _DEFAULT_MODEL,
    *,
    temperature: float = 0.7,
    max_tokens: int | None = None,
    client: AsyncOpenAI | None = None,
) -> str:
    """
    Send a messages list and return the assistant's reply (async, non-streaming).

    This is the single low-level primitive used by Session.ask() and complete_sync().
    """
    _client = client or make_client(model)
    kwargs: dict = {"model": model, "messages": messages, "temperature": temperature}
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens

    logger.debug(max_tokens)

    try:
        resp = await _client.chat.completions.create(**kwargs)
    except Exception as e:
        if "temperature" in str(e).lower():
            kwargs.pop("temperature")
            resp = await _client.chat.completions.create(**kwargs)
        else:
            raise

    return resp.choices[0].message.content or ""


async def _stream(
    messages: list[dict],
    model: str = _DEFAULT_MODEL,
    *,
    temperature: float = 0.7,
    max_tokens: int | None = None,
    client: AsyncOpenAI | None = None,
) -> AsyncGenerator[str, None]:
    """Async streaming — internal, used by Session.ask_stream()."""
    _client = client or make_client(model)
    kwargs: dict = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "stream": True,
    }
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens

    response = await _client.chat.completions.create(**kwargs)
    async for chunk in response:
        content = chunk.choices[0].delta.content
        if content:
            yield content


# ── sync wrappers ──────────────────────────────────────────────────────────────

def complete_sync(
    messages: list[dict],
    model: str = _DEFAULT_MODEL,
    *,
    temperature: float = 0.7,
    max_tokens: int | None = None,
) -> str:
    """
    Synchronous non-streaming completion. Uses the sync OpenAI client directly.

    Safe to call from scripts, background threads, and sync Flask route handlers.

    Example:
        reply = complete_sync(
            [{"role": "user", "content": "Explain yin-yang"}],
            temperature=0.3,
        )
    """
    client = make_sync_client(model)
    kwargs: dict = {"model": model, "messages": messages, "temperature": temperature}
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens

    logger.debug(max_tokens)

    try:
        resp = client.chat.completions.create(**kwargs)
    except Exception as e:
        if "temperature" in str(e).lower():
            kwargs.pop("temperature")
            resp = client.chat.completions.create(**kwargs)
        else:
            raise

    return resp.choices[0].message.content or ""


def stream_sync(
    messages: list[dict],
    model: str = _DEFAULT_MODEL,
    *,
    temperature: float = 0.7,
    max_tokens: int | None = None,
) -> Generator[str, None, None]:
    """
    Synchronous streaming generator. Safe to use in background threads.

    Yields text chunks as they arrive from the API, just like iterating over
    the raw OpenAI streaming response — but without any boilerplate.

    Example (background thread):
        chunks = []
        for chunk in stream_sync(messages, temperature=0.7, max_tokens=2000):
            chunks.append(chunk)
            update_ui(''.join(chunks))
    """
    client = make_sync_client(model)
    kwargs: dict = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "stream": True,
    }
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens

    response = client.chat.completions.create(**kwargs)
    for chunk in response:
        content = chunk.choices[0].delta.content
        if content:
            yield content


# ── Config dataclass ───────────────────────────────────────────────────────────

@dataclass
class Config:
    """
    All tuneable parameters in one place.

    Attributes:
        model:       Model name; provider auto-detected from prefix. Default: deepseek-chat.
        temperature: Sampling temperature.
        max_tokens:  Output token cap (None = provider default).
        system:      System prompt injected at the start of every conversation.
    """
    model: str = field(default_factory=lambda: _DEFAULT_MODEL)
    temperature: float = 0.7
    max_tokens: int | None = None
    system: str | None = None

    def copy(self) -> "Config":
        return copy.copy(self)


# ── Session ────────────────────────────────────────────────────────────────────

class Session:
    """
    Developer-oriented conversation session.

    Messages are exposed as a plain list and support standard access patterns:
        s[i]       → get message dict at index i
        s[i] = d   → replace message at index i with dict d
        del s[i]   → remove message at index i
        s[a:b]     → new Session whose messages are messages[a:b]
        len(s)     → number of messages

    Args:
        config: A Config instance. Defaults to Config() (deepseek-chat, temp=0.7).
        client: Optional pre-built AsyncOpenAI client.

    Example:
        s = Session(Config(model="deepseek-chat", system="You are a TCM expert."))
        reply = await s.ask("What is qi?")
        async for chunk in s.ask_stream("Explain the five elements"):
            print(chunk, end="")
    """

    def __init__(
        self,
        config: "Config | None" = None,
        *,
        client: AsyncOpenAI | None = None,
    ):
        self.config = config or Config()
        self._client: AsyncOpenAI | None = client
        self.messages: list[dict] = []
        if self.config.system:
            self.messages.append({"role": "system", "content": self.config.system})

    @property
    def client(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = make_client(self.config.model)
        return self._client

    # ── list-like interface ────────────────────────────────────────────────────

    def __len__(self) -> int:
        return len(self.messages)

    def __getitem__(self, index: int | slice) -> "dict | Session":
        if isinstance(index, slice):
            new = Session(self.config.copy(), client=self._client)
            new.messages = copy.deepcopy(self.messages[index])
            return new
        return self.messages[index]

    def __setitem__(self, index: int, value: dict) -> None:
        self.messages[index] = value

    def __delitem__(self, index: int | slice) -> None:
        del self.messages[index]

    def append(self, role: str, content: str) -> None:
        """Append a message without calling the API."""
        self.messages.append({"role": role, "content": content})

    def insert(self, index: int, role: str, content: str) -> None:
        """Insert a message at position index without calling the API."""
        self.messages.insert(index, {"role": role, "content": content})

    def remove(self, index: int) -> dict:
        """Remove and return the message at index. Supports negative indices."""
        return self.messages.pop(index)

    def clear(self) -> None:
        """Erase all turns, re-inserting the system prompt from config."""
        self.messages = []
        if self.config.system:
            self.messages.append({"role": "system", "content": self.config.system})

    # ── config hot-swap ────────────────────────────────────────────────────────

    def reconfigure(self, **kwargs) -> None:
        """
        Update any Config field at runtime, even mid-conversation.

        Supported kwargs: model, temperature, max_tokens, system.
        If 'model' changes, the client is rebuilt on the next API call.
        If 'system' changes, the system message in memory is updated in-place.
        """
        valid = {"model", "temperature", "max_tokens", "system"}
        for key in kwargs:
            if key not in valid:
                raise ValueError(f"Unknown config field: '{key}'. Valid: {valid}")
            setattr(self.config, key, kwargs[key])

        if "model" in kwargs:
            self._client = None

        if "system" in kwargs:
            idx = next((i for i, m in enumerate(self.messages) if m["role"] == "system"), None)
            if kwargs["system"] is None:
                if idx is not None:
                    self.messages.pop(idx)
            elif idx is not None:
                self.messages[idx]["content"] = kwargs["system"]
            else:
                self.messages.insert(0, {"role": "system", "content": kwargs["system"]})

    # ── API calls ──────────────────────────────────────────────────────────────

    async def ask(self, question: str) -> str:
        """Append a user message, call the API, record the reply, and return it."""
        self.messages.append({"role": "user", "content": question})
        reply = await complete(
            self.messages, self.config.model,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
            client=self.client,
        )
        self.messages.append({"role": "assistant", "content": reply})
        return reply

    async def ask_stream(self, question: str) -> AsyncGenerator[str, None]:
        """
        Streaming variant of ask(). Yields text chunks; history updated on completion.

        Example:
            async for chunk in s.ask_stream("Explain this line by line"):
                print(chunk, end="", flush=True)
        """
        self.messages.append({"role": "user", "content": question})
        collected: list[str] = []
        async for chunk in _stream(
            self.messages, self.config.model,
            temperature=self.config.temperature,
            max_tokens=self.config.max_tokens,
            client=self.client,
        ):
            collected.append(chunk)
            yield chunk
        self.messages.append({"role": "assistant", "content": "".join(collected)})

    # ── fork / export / load ───────────────────────────────────────────────────

    def fork(self) -> "Session":
        """Return a deep copy of this session. Both branches evolve independently."""
        new = Session(self.config.copy())
        new.messages = copy.deepcopy(self.messages)
        return new

    def export(self) -> dict:
        """Serialise to a plain dict (JSON-safe)."""
        return {
            "config": {
                "model": self.config.model,
                "temperature": self.config.temperature,
                "max_tokens": self.config.max_tokens,
                "system": self.config.system,
            },
            "messages": copy.deepcopy(self.messages),
        }

    def save(self, path: str | Path) -> None:
        """Write export() output to a JSON file."""
        Path(path).write_text(json.dumps(self.export(), ensure_ascii=False, indent=2))

    @classmethod
    def load(cls, data: dict | str | Path, *, client: AsyncOpenAI | None = None) -> "Session":
        """
        Restore a session from export() output, a JSON string, or a file path.

        Example:
            s = Session.load("session.json")
        """
        if isinstance(data, (str, Path)):
            path = Path(data)
            data = json.loads(path.read_text()) if path.exists() else json.loads(data)

        cfg_data = data.get("config", {})
        cfg = Config(
            model=cfg_data.get("model", "deepseek-chat"),
            temperature=cfg_data.get("temperature", 0.7),
            max_tokens=cfg_data.get("max_tokens"),
            system=cfg_data.get("system"),
        )
        session = cls(cfg, client=client)
        session.messages = copy.deepcopy(data.get("messages", []))
        return session

    def __repr__(self) -> str:
        turns = sum(1 for m in self.messages if m["role"] != "system")
        return (
            f"Session(model={self.config.model!r}, "
            f"temperature={self.config.temperature}, "
            f"turns={turns})"
        )
