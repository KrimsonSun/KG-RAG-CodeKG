from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from adaptive_kg.llm import (
    AnthropicClient,
    GeminiClient,
    OpenAICompatibleClient,
    OpenRouterClient,
    create_api_llm,
    load_dotenv,
)


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


def test_openai_compatible_client_uses_chat_completions(monkeypatch) -> None:
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.header_items())
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse({"choices": [{"message": {"content": "answer"}}]})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    client = OpenAICompatibleClient(model="gpt-test", api_key="secret", base_url="https://api.example/v1")

    assert client.generate("hello", max_tokens=42) == "answer"
    assert captured["url"] == "https://api.example/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer secret"
    assert captured["body"]["model"] == "gpt-test"
    assert captured["body"]["messages"][0]["content"] == "hello"
    assert captured["body"]["max_tokens"] == 42


def test_openrouter_is_openai_compatible() -> None:
    client = OpenRouterClient(model="openrouter-model", api_key="secret")

    assert client.base_url == "https://openrouter.ai/api/v1"


def test_anthropic_client_uses_messages_api(monkeypatch) -> None:
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.header_items())
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse({"content": [{"type": "text", "text": "claude answer"}]})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    client = AnthropicClient(model="claude-test", api_key="secret")

    assert client.generate("hello") == "claude answer"
    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    assert captured["headers"]["X-api-key"] == "secret"
    assert captured["headers"]["Anthropic-version"] == "2023-06-01"
    assert captured["body"]["model"] == "claude-test"
    assert captured["body"]["messages"][0]["content"] == "hello"


def test_gemini_client_uses_generate_content(monkeypatch) -> None:
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse({
            "candidates": [{"content": {"parts": [{"text": "gemini answer"}]}}]
        })

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    client = GeminiClient(model="gemini-test", api_key="secret")

    assert client.generate("hello", max_tokens=24) == "gemini answer"
    assert captured["url"].startswith(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-test:generateContent"
    )
    assert "key=secret" in captured["url"]
    assert captured["body"]["contents"][0]["parts"][0]["text"] == "hello"
    assert captured["body"]["generationConfig"]["maxOutputTokens"] == 24


def test_create_api_llm_loads_provider_keys_from_env(monkeypatch, tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join([
            _env_line("OPENAI_API_KEY", "openai-secret"),
            _env_line("ANTHROPIC_API_KEY", "anthropic-secret"),
            _env_line("GEMINI_API_KEY", "gemini-secret"),
            _env_line("OPENROUTER_API_KEY", "openrouter-secret"),
            _env_line("KG_RAG_API_KEY", "custom-secret"),
            _env_line("KG_RAG_BASE_URL", "https://custom.example/v1"),
            "",
        ]),
        encoding="utf-8",
    )
    for key in [
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
        "OPENROUTER_API_KEY",
        "KG_RAG_API_KEY",
        "KG_RAG_BASE_URL",
    ]:
        monkeypatch.delenv(key, raising=False)

    load_dotenv(env_file)

    assert create_api_llm(provider="openai", model="m").api_key == "openai-secret"
    assert create_api_llm(provider="anthropic", model="m").api_key == "anthropic-secret"
    assert create_api_llm(provider="gemini", model="m").api_key == "gemini-secret"
    assert create_api_llm(provider="openrouter", model="m").api_key == "openrouter-secret"
    custom = create_api_llm(provider="custom", model="m")
    assert custom.api_key == "custom-secret"
    assert custom.base_url == "https://custom.example/v1"


def _env_line(key: str, value: str) -> str:
    return f"{key}={value}"
