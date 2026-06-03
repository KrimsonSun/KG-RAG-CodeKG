import numpy as np

from adaptive_kg import encoder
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
