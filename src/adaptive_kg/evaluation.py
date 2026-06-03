"""Small evaluation harness for code KG-RAG plus local LLMs."""

from __future__ import annotations

from dataclasses import dataclass

from .graph import Subgraph
from .llm import LocalLLM
from .retriever import GraphRetriever


@dataclass
class CodeQuestion:
    question: str
    expected_symbols: list[str]


@dataclass
class CodeEvalResult:
    question: str
    answer: str
    context_symbols: list[str]
    expected_symbols: list[str]
    context_hit: bool
    answer_hit: bool


class CodeRAGEvaluator:
    """Retrieve graph context, ask a local model, and score symbol grounding."""

    def __init__(self, retriever: GraphRetriever, llm: LocalLLM) -> None:
        self.retriever = retriever
        self.llm = llm

    def evaluate_one(
        self,
        item: CodeQuestion,
        *,
        top_k: int = 5,
        hops: int = 1,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> CodeEvalResult:
        subgraph = self.retriever.retrieve(
            item.question,
            top_k=top_k,
            hops=hops,
            node_types={"Class", "Function", "Method", "File"},
        )
        prompt = build_code_prompt(item.question, subgraph)
        answer = self.llm.generate(prompt, temperature=temperature, max_tokens=max_tokens)
        context_symbols = [
            node.name for node in subgraph.nodes
            if node.type in {"Class", "Function", "Method", "File"}
        ]
        context_hit = all(expected in context_symbols for expected in item.expected_symbols)
        answer_hit = all(expected in answer for expected in item.expected_symbols)
        return CodeEvalResult(
            question=item.question,
            answer=answer,
            context_symbols=context_symbols,
            expected_symbols=item.expected_symbols,
            context_hit=context_hit,
            answer_hit=answer_hit,
        )

    def evaluate(self, items: list[CodeQuestion], **kwargs) -> list[CodeEvalResult]:
        return [self.evaluate_one(item, **kwargs) for item in items]


def build_code_prompt(question: str, subgraph: Subgraph) -> str:
    blocks: list[str] = []
    for node in sorted(subgraph.nodes, key=lambda item: item.name):
        path = node.metadata.get("path", "")
        start = node.metadata.get("start")
        loc = f"{path}:{start}" if start is not None else path
        blocks.append(
            f"[{node.type}] {node.name} {loc}\n"
            f"{node.description[:1200]}"
        )
    context = "\n\n---\n\n".join(blocks)
    return (
        "You are evaluating a code repository using only the supplied graph context.\n"
        "Answer concisely. Name the exact symbol(s) you used as evidence.\n\n"
        f"Question: {question}\n\n"
        f"Graph context:\n{context}\n"
    )
