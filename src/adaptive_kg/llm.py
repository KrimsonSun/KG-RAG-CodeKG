"""LLM interfaces for KG-RAG evaluation and non-MCP fallback modes."""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class LocalLLM(Protocol):
    def generate(self, prompt: str, *, temperature: float = 0.0, max_tokens: int = 512) -> str:
        ...


@dataclass
class OllamaClient:
    """Minimal Ollama-compatible client using only the Python stdlib."""

    model: str
    base_url: str = "http://localhost:11434"
    timeout_s: float = 120.0
    think: bool | None = None

    def generate(self, prompt: str, *, temperature: float = 0.0, max_tokens: int = 512) -> str:
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        if self.think is not None:
            payload["think"] = self.think
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.base_url.rstrip("/") + "/api/generate",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise RuntimeError(
                f"Could not reach local Ollama at {self.base_url}. "
                "Start Ollama and pull a model before running this evaluator."
            ) from exc
        return str(body.get("response", ""))


@dataclass
class OpenAICompatibleClient:
    """Minimal OpenAI-compatible chat-completions client using only stdlib."""

    model: str
    api_key: str
    base_url: str = "https://api.openai.com/v1"
    timeout_s: float = 120.0
    app_name: str = "KG-RAG-CodeKG"
    api_key_header: str = "Authorization"
    api_key_prefix: str = "Bearer "

    def generate(self, prompt: str, *, temperature: float = 0.0, max_tokens: int = 512) -> str:
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.base_url.rstrip("/") + "/chat/completions",
            data=data,
            headers={
                "Content-Type": "application/json",
                self.api_key_header: f"{self.api_key_prefix}{self.api_key}",
                "X-Title": self.app_name,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise RuntimeError(
                f"Could not reach OpenAI-compatible API at {self.base_url}. "
                "Check network access and API settings."
            ) from exc

        choices = body.get("choices") or []
        if not choices:
            return ""
        message = choices[0].get("message", {})
        return str(message.get("content", ""))


@dataclass
class OpenRouterClient(OpenAICompatibleClient):
    """OpenRouter uses the OpenAI-compatible chat-completions shape."""

    base_url: str = "https://openrouter.ai/api/v1"


@dataclass
class AnthropicClient:
    """Minimal Anthropic Messages API client using only the Python stdlib."""

    model: str
    api_key: str
    base_url: str = "https://api.anthropic.com"
    timeout_s: float = 120.0
    anthropic_version: str = "2023-06-01"

    def generate(self, prompt: str, *, temperature: float = 0.0, max_tokens: int = 512) -> str:
        payload = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [{"role": "user", "content": prompt}],
        }
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.base_url.rstrip("/") + "/v1/messages",
            data=data,
            headers={
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": self.anthropic_version,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise RuntimeError("Could not reach Anthropic. Check network access and API settings.") from exc

        blocks = body.get("content") or []
        return "".join(str(block.get("text", "")) for block in blocks if block.get("type") == "text")


@dataclass
class GeminiClient:
    """Minimal Gemini generateContent client using only the Python stdlib."""

    model: str
    api_key: str
    base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    timeout_s: float = 120.0

    def generate(self, prompt: str, *, temperature: float = 0.0, max_tokens: int = 512) -> str:
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        data = json.dumps(payload).encode("utf-8")
        encoded_model = urllib.parse.quote(self.model, safe="")
        url = f"{self.base_url.rstrip('/')}/models/{encoded_model}:generateContent"
        url = f"{url}?key={urllib.parse.quote(self.api_key, safe='')}"
        request = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise RuntimeError("Could not reach Gemini. Check network access and API settings.") from exc

        candidates = body.get("candidates") or []
        if not candidates:
            return ""
        parts = candidates[0].get("content", {}).get("parts") or []
        return "".join(str(part.get("text", "")) for part in parts)


def create_api_llm(
    *,
    provider: str,
    model: str,
    api_key: str | None = None,
    base_url: str | None = None,
    timeout_s: float = 120.0,
) -> LocalLLM:
    """Create a provider client for non-MCP API-backed model calls."""

    provider_key = provider.lower().replace("-", "_")
    if provider_key == "openai":
        return OpenAICompatibleClient(
            model=model,
            api_key=api_key or require_env("OPENAI_API_KEY"),
            base_url=base_url or "https://api.openai.com/v1",
            timeout_s=timeout_s,
        )
    if provider_key in {"anthropic", "claude"}:
        return AnthropicClient(
            model=model,
            api_key=api_key or require_env("ANTHROPIC_API_KEY"),
            base_url=base_url or "https://api.anthropic.com",
            timeout_s=timeout_s,
        )
    if provider_key == "gemini":
        return GeminiClient(
            model=model,
            api_key=api_key or require_env("GEMINI_API_KEY"),
            base_url=base_url or "https://generativelanguage.googleapis.com/v1beta",
            timeout_s=timeout_s,
        )
    if provider_key == "openrouter":
        return OpenRouterClient(
            model=model,
            api_key=api_key or require_env("OPENROUTER_API_KEY"),
            base_url=base_url or "https://openrouter.ai/api/v1",
            timeout_s=timeout_s,
        )
    if provider_key == "custom":
        return OpenAICompatibleClient(
            model=model,
            api_key=api_key or require_env("KG_RAG_API_KEY"),
            base_url=base_url or require_env("KG_RAG_BASE_URL"),
            timeout_s=timeout_s,
        )
    raise ValueError(f"Unsupported provider: {provider}")


def load_dotenv(path: str | Path) -> dict[str, str]:
    """Load simple KEY=VALUE pairs into os.environ without overriding existing values."""

    env_path = Path(path)
    loaded: dict[str, str] = {}
    if not env_path.exists():
        return loaded
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = _strip_env_value(value.strip())
        if not key:
            continue
        loaded[key] = value
        os.environ.setdefault(key, value)
    return loaded


def require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} is required for non-MCP API-backed model calls.")
    return value


def _strip_env_value(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value
