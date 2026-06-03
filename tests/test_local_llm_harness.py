from __future__ import annotations

from pathlib import Path

from adaptive_kg import (
    CodeGraphIndexer,
    CodeQuestion,
    CodeRAGEvaluator,
    GraphRetriever,
    HashingTextEncoder,
    InMemoryKG,
)

from tests.test_code_graph_scaffold import _write_sample_repo


class FakeLocalLLM:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate(self, prompt: str, *, temperature: float = 0.0, max_tokens: int = 512) -> str:
        self.prompts.append(prompt)
        if "AdaptiveEMAUpdater.base_alpha" in prompt:
            return "Use AdaptiveEMAUpdater.base_alpha as the evidence symbol."
        return "No grounded symbol found."


def test_local_llm_evaluator_scores_context_and_answer_hits(tmp_path: Path) -> None:
    _write_sample_repo(tmp_path)
    encoder = HashingTextEncoder(dim=512)
    graph = InMemoryKG()
    CodeGraphIndexer(graph=graph, encoder=encoder).index(tmp_path)

    fake_llm = FakeLocalLLM()
    evaluator = CodeRAGEvaluator(GraphRetriever(graph, encoder), fake_llm)
    result = evaluator.evaluate_one(
        CodeQuestion(
            "where is base alpha computed from observation count",
            ["AdaptiveEMAUpdater.base_alpha"],
        ),
        top_k=4,
        hops=1,
    )

    assert result.context_hit
    assert result.answer_hit
    assert fake_llm.prompts
    assert "Graph context:" in fake_llm.prompts[0]
    assert "AdaptiveEMAUpdater.base_alpha" in fake_llm.prompts[0]
