"""Evaluate code KG-RAG with local or API-backed models.

Examples:
    PYTHONPATH=src python -m scripts.evaluate_local_llm . --model qwen3:30b
    PYTHONPATH=src python -m scripts.evaluate_local_llm . --provider openai --model gpt-4o-mini
    PYTHONPATH=src python -m scripts.evaluate_local_llm . --provider anthropic --model claude-sonnet-4-20250514
    PYTHONPATH=src python -m scripts.evaluate_local_llm . --provider gemini --model gemini-2.0-flash
    PYTHONPATH=src python -m scripts.evaluate_local_llm . --questions questions.jsonl --model qwen3:8b --no-think

The JSONL format is:
    {"question": "...", "expected_symbols": ["AdaptiveEMAUpdater.base_alpha"]}
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from adaptive_kg import (
    CodeGraphIndexer,
    CodeQuestion,
    CodeRAGEvaluator,
    GraphRetriever,
    HashingTextEncoder,
    InMemoryKG,
    OllamaClient,
    create_api_llm,
    load_dotenv,
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "--provider",
        choices=["ollama", "openai", "anthropic", "claude", "gemini", "openrouter", "custom"],
        default="ollama",
        help="Model provider. MCP users do not need this; it is for direct evaluator calls.",
    )
    parser.add_argument("--model", required=True, help="Model name for the selected provider")
    parser.add_argument("--base-url", help="Provider base URL. Required for custom unless KG_RAG_BASE_URL is set.")
    parser.add_argument("--api-key", help="API key for direct non-MCP provider calls")
    parser.add_argument("--env-file", type=Path, default=Path(".env"), help="Local dotenv file for API-backed calls")
    parser.add_argument("--timeout-s", type=float, default=120.0)
    parser.add_argument("--questions", type=Path)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--hops", type=int, default=1)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--max-tokens", type=int, default=1024)
    think_group = parser.add_mutually_exclusive_group()
    think_group.add_argument("--think", action="store_true", help="Pass think=true to Ollama for thinking models")
    think_group.add_argument("--no-think", action="store_true", help="Pass think=false for low-latency smoke tests")
    args = parser.parse_args()

    load_dotenv(args.env_file)
    items = _load_questions(args.questions)
    encoder = HashingTextEncoder(dim=512)
    graph = InMemoryKG()
    CodeGraphIndexer(graph=graph, encoder=encoder).index(args.root)

    llm = _make_llm(args)
    evaluator = CodeRAGEvaluator(
        GraphRetriever(graph, encoder),
        llm,
    )
    results = evaluator.evaluate(
        items,
        top_k=args.top_k,
        hops=args.hops,
        temperature=args.temperature,
        max_tokens=args.max_tokens,
    )

    context_hits = sum(result.context_hit for result in results)
    answer_hits = sum(result.answer_hit for result in results)
    print(
        f"context_hit={context_hits}/{len(results)} "
        f"answer_symbol_hit={answer_hits}/{len(results)}"
    )
    for result in results:
        print("\nQ:", result.question)
        print("expected:", ", ".join(result.expected_symbols))
        print("context_hit:", result.context_hit, "answer_hit:", result.answer_hit)
        print("answer:", result.answer.strip()[:1000])


def _load_questions(path: Path | None) -> list[CodeQuestion]:
    if path is None:
        return [
            CodeQuestion("where is base alpha computed from observation count", ["AdaptiveEMAUpdater.base_alpha"]),
            CodeQuestion("where is graph neighbor expansion implemented", ["InMemoryKG.neighbors"]),
            CodeQuestion("where does the repository indexer skip hidden folders", ["CodeGraphIndexer._iter_indexable_files"]),
        ]
    items: list[CodeQuestion] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            payload = json.loads(line)
            items.append(CodeQuestion(payload["question"], list(payload["expected_symbols"])))
    return items


def _think_value(args: argparse.Namespace) -> bool | None:
    if args.think:
        return True
    if args.no_think:
        return False
    return None


def _make_llm(args: argparse.Namespace):
    if args.provider == "ollama":
        return OllamaClient(
            model=args.model,
            base_url=args.base_url or "http://localhost:11434",
            timeout_s=args.timeout_s,
            think=_think_value(args),
        )
    return create_api_llm(
        provider=args.provider,
        model=args.model,
        api_key=args.api_key,
        base_url=args.base_url,
        timeout_s=args.timeout_s,
    )


if __name__ == "__main__":
    main()
