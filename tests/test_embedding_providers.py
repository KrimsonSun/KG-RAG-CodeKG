import numpy as np
import pytest

from adaptive_kg import encoder
from adaptive_kg.api import KGService
from adaptive_kg.encoder import create_text_encoder


def test_default_text_encoder_is_offline_hashing(monkeypatch) -> None:
    monkeypatch.delenv("ADAPTIVE_KG_EMBEDDING_PROVIDER", raising=False)

    text_encoder = create_text_encoder(dim=32)
    vector = text_encoder.encode("Adaptive KG repo memory")

    assert text_encoder.dim == 32
    assert vector.shape == (32,)
    assert np.linalg.norm(vector) > 0


def test_openai_embedding_provider_is_opt_in(monkeypatch) -> None:
    calls = []

    def fake_post_json(url, payload, *, headers, timeout):
        calls.append((url, payload, headers, timeout))
        return {"data": [{"embedding": [3.0, 4.0]}]}

    monkeypatch.setenv("ADAPTIVE_KG_EMBEDDING_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    monkeypatch.setattr(encoder, "_post_json", fake_post_json)

    text_encoder = create_text_encoder()
    vector = text_encoder.encode("where is MCP configured")

    assert calls[0][0] == "https://api.openai.com/v1/embeddings"
    assert calls[0][1]["model"] == "text-embedding-3-small"
    assert calls[0][2]["Authorization"] == "Bearer secret"
    assert np.allclose(vector, np.array([0.6, 0.8]))
    assert text_encoder.dim == 2


def test_gemini_embedding_provider(monkeypatch) -> None:
    calls = []

    def fake_post_json(url, payload, *, headers, timeout):
        calls.append((url, payload, headers, timeout))
        return {"embedding": {"values": [0.0, 5.0]}}

    monkeypatch.setenv("ADAPTIVE_KG_EMBEDDING_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret")
    monkeypatch.setattr(encoder, "_post_json", fake_post_json)

    text_encoder = create_text_encoder()
    vector = text_encoder.encode("typed graph retrieval")

    assert calls[0][0].endswith("/models/gemini-embedding-001:embedContent")
    assert calls[0][1]["taskType"] == "SEMANTIC_SIMILARITY"
    assert calls[0][2]["x-goog-api-key"] == "gemini-secret"
    assert np.allclose(vector, np.array([0.0, 1.0]))


def test_embedding_profile_blocks_model_changes(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("ADAPTIVE_KG_EMBEDDING_PROVIDER", raising=False)
    (tmp_path / "app.py").write_text("def search_graph(query):\n    return query.lower()\n", encoding="utf-8")

    KGService(encoder_dim=32).index_workspace(tmp_path, agent_export=False)

    with pytest.raises(ValueError, match="Embedding model profile changed"):
        KGService(encoder_dim=64).query("where is search graph", root=tmp_path)


def test_embedding_profile_requires_confirmation_for_provider_switch(monkeypatch, tmp_path) -> None:
    (tmp_path / "app.py").write_text("def configure_mcp():\n    return True\n", encoding="utf-8")
    first = encoder.OpenAICompatibleEmbeddingEncoder(
        provider="openai",
        base_url="https://api.openai.com/v1",
        api_key="unused",
        model="text-embedding-3-small",
    )
    second = encoder.OpenAICompatibleEmbeddingEncoder(
        provider="custom",
        base_url="https://proxy.example/v1",
        api_key="unused",
        model="text-embedding-3-small",
    )
    monkeypatch.setattr(first, "encode_many", lambda texts: [np.array([1.0, 0.0]) for _ in texts])
    monkeypatch.setattr(second, "encode_many", lambda texts: [np.array([1.0, 0.0]) for _ in texts])

    KGService(encoder=first).index_workspace(tmp_path, agent_export=False)
    with pytest.raises(ValueError, match="Confirm provider switch"):
        KGService(encoder=second).index_workspace(tmp_path, agent_export=False)

    result = KGService(encoder=second).index_workspace(
        tmp_path,
        agent_export=False,
        allow_embedding_provider_switch=True,
    )
    assert result["embedding_profile"]["status"] == "provider_switch_confirmed"
