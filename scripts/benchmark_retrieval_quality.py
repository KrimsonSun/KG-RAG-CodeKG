"""Labeled retrieval-quality benchmark for repo-memory KG-RAG.

This benchmark measures whether retrieval returns the expected file/symbol for
queries that are intentionally less exact than grep-style symbol lookup.
"""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from adaptive_kg.api import KGService
from adaptive_kg.baselines import FlatVectorChunkRetriever, KeywordChunkRetriever
from adaptive_kg.encoder import HashingTextEncoder, TextEncoder, create_text_encoder


SELF_QUERIES = [
    {
        "query": "where does the extension configure MCP for Claude Code Cursor or Antigravity",
        "expected": ["vscode-extension/extension.js"],
        "category": "semantic_integration",
    },
    {
        "query": "how are query results packed so the agent does not exceed its context budget",
        "expected": ["src/adaptive_kg/api.py"],
        "category": "context_budget",
    },
    {
        "query": "where are real embedding API responses converted into normalized vectors",
        "expected": ["src/adaptive_kg/encoder.py"],
        "category": "embedding_backend",
    },
    {
        "query": "where is adaptive EMA used to merge a new observation into node memory",
        "expected": ["src/adaptive_kg/writer.py", "src/adaptive_kg/ema.py"],
        "category": "adaptive_memory",
    },
    {
        "query": "which code exposes the repo graph query tool to an agent over MCP",
        "expected": ["src/adaptive_kg/coding/mcp.py"],
        "category": "mcp_tooling",
    },
    {
        "query": "where does the VS Code sidebar show graph footprint and active project scope",
        "expected": ["vscode-extension/extension.js"],
        "category": "ux_footprint",
    },
    {
        "query": "where are Python functions classes imports and calls extracted into graph nodes and edges",
        "expected": ["src/adaptive_kg/code_graph.py"],
        "category": "static_graph",
    },
]

VSCODE_SAMPLE_QUERIES = [
    {
        "query": "where is the cat webview panel created and wired to extension messages",
        "expected": ["webview-sample/src/extension.ts"],
        "category": "webview",
    },
    {
        "query": "where does the GitHub auth sample request or store an authentication session",
        "expected": ["github-authentication-sample/src/credentials.ts", "github-authentication-sample/src/extension.ts"],
        "category": "auth",
    },
    {
        "query": "where are chat participant tools declared for the VS Code chat sample",
        "expected": ["chat-sample/src/tools.ts", "chat-sample/src/toolParticipant.ts"],
        "category": "agent_tools",
    },
    {
        "query": "where does the custom editor implement paw drawing and cat scratch editors",
        "expected": ["custom-editor-sample/src/pawDrawEditor.ts", "custom-editor-sample/src/catScratchEditor.ts"],
        "category": "custom_editor",
    },
    {
        "query": "where is a content provider used to render generated readonly documents",
        "expected": ["contentprovider-sample/src/provider.ts", "contentprovider-sample/src/extension.ts"],
        "category": "virtual_docs",
    },
]


@dataclass
class QueryCase:
    query: str
    expected: list[str]
    category: str = "general"


class MemoizedEncoder:
    """In-memory cache so KG and flat-vector baselines reuse expensive vectors."""

    def __init__(self, inner: TextEncoder) -> None:
        self.inner = inner
        self.cache = {}

    @property
    def dim(self) -> int:
        return self.inner.dim

    def encode(self, text: str):
        cached = self.cache.get(text)
        if cached is not None:
            return cached
        vector = self.inner.encode(text)
        self.cache[text] = vector
        return vector

    def encode_many(self, texts):
        items = list(texts)
        vectors = [self.cache.get(text) for text in items]
        missing_positions = [index for index, vector in enumerate(vectors) if vector is None]
        if missing_positions:
            missing_texts = [items[index] for index in missing_positions]
            encode_many = getattr(self.inner, "encode_many", None)
            new_vectors = encode_many(missing_texts) if callable(encode_many) else [
                self.inner.encode(text) for text in missing_texts
            ]
            for index, vector in zip(missing_positions, new_vectors):
                self.cache[items[index]] = vector
                vectors[index] = vector
        return vectors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path, help="Repository root to benchmark")
    parser.add_argument("--suite", choices=["self", "vscode-samples"], default="self")
    parser.add_argument("--cases", type=Path, help="Optional JSON file with [{query, expected, category}]")
    parser.add_argument("--provider", action="append", default=[], help="Encoder provider to run: hashing, openrouter, openai, gemini, custom")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--out", type=Path, help="Optional JSON output path")
    parser.add_argument("--json", action="store_true", help="Print JSON only")
    args = parser.parse_args()

    cases = load_cases(args)
    providers = args.provider or ["hashing"]
    payload = {
        "root": str(args.root.resolve()),
        "suite": args.suite,
        "cases": [case.__dict__ for case in cases],
        "providers": [
            run_provider(args.root.resolve(), cases, provider=provider, top_k=args.top_k)
            for provider in providers
        ],
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print_report(payload)
        if args.out:
            print(f"\nWrote JSON benchmark payload to {args.out}")
    return 0


def load_cases(args: argparse.Namespace) -> list[QueryCase]:
    if args.cases:
        raw_cases = json.loads(args.cases.read_text(encoding="utf-8"))
    elif args.suite == "vscode-samples":
        raw_cases = VSCODE_SAMPLE_QUERIES
    else:
        raw_cases = SELF_QUERIES
    return [
        QueryCase(
            query=item["query"],
            expected=list(item["expected"]),
            category=item.get("category", "general"),
        )
        for item in raw_cases
    ]


def run_provider(root: Path, cases: list[QueryCase], *, provider: str, top_k: int) -> dict:
    encoder = MemoizedEncoder(create_text_encoder(dim=512, provider=provider))
    service = KGService(encoder=encoder)
    with tempfile.TemporaryDirectory(prefix=f"adaptive-kg-quality-{provider}-") as tmpdir:
        graph_path = Path(tmpdir) / "graph.pkl"
        cold_index_s, index_result = timed(lambda: service.index_workspace(
            root,
            graph_path=graph_path,
            incremental=True,
            agent_export=False,
        ))
        kg_cases = []
        for case in cases:
            elapsed, result = timed(lambda c=case: service.query(
                c.query,
                root=root,
                graph_path=graph_path,
                top_k=top_k,
                hops=1,
                ensure_indexed=False,
            ))
            hit_paths = [str(hit.get("path", "")) for hit in result["hits"]]
            kg_cases.append(score_case(case, hit_paths, elapsed, result["hits"]))

        keyword_build_s, keyword = timed(lambda: KeywordChunkRetriever.from_root(root))
        keyword_cases = []
        for case in cases:
            elapsed, hits = timed(lambda c=case: keyword.search(c.query, top_k=top_k))
            hit_paths = [hit.chunk.id for hit in hits]
            keyword_cases.append(score_case(case, hit_paths, elapsed, hit_paths))

        flat_build_s, flat = timed(lambda: FlatVectorChunkRetriever.from_root(root, encoder=encoder))
        flat_cases = []
        for case in cases:
            elapsed, hits = timed(lambda c=case: flat.search(c.query, top_k=top_k))
            hit_paths = [hit.chunk.id for hit in hits]
            flat_cases.append(score_case(case, hit_paths, elapsed, hit_paths))

    return {
        "provider": provider,
        "encoder_cache_size": len(encoder.cache),
        "index_stats": index_result["stats"],
        "kg": summarize_system(kg_cases, build_s=cold_index_s),
        "keyword": summarize_system(keyword_cases, build_s=keyword_build_s),
        "flat_vector": summarize_system(flat_cases, build_s=flat_build_s),
        "case_results": {
            "kg": kg_cases,
            "keyword": keyword_cases,
            "flat_vector": flat_cases,
        },
    }


def score_case(case: QueryCase, hit_paths: list[str], elapsed_s: float, raw_hits) -> dict:
    rank = first_matching_rank(hit_paths, case.expected)
    return {
        "query": case.query,
        "category": case.category,
        "expected": case.expected,
        "rank": rank,
        "hit_at_1": rank == 1,
        "hit_at_3": rank is not None and rank <= 3,
        "mrr": 0.0 if rank is None else 1.0 / rank,
        "elapsed_s": elapsed_s,
        "hits": hit_paths[:5],
        "raw_hits": raw_hits[:3] if isinstance(raw_hits, list) else raw_hits,
    }


def first_matching_rank(hit_paths: list[str], expected: list[str]) -> int | None:
    for index, hit_path in enumerate(hit_paths, start=1):
        normalized = hit_path.replace("\\", "/")
        if any(expect in normalized for expect in expected):
            return index
    return None


def summarize_system(cases: list[dict], *, build_s: float) -> dict:
    n = len(cases) or 1
    timings = [case["elapsed_s"] for case in cases]
    return {
        "build_s": build_s,
        "hit_at_1": sum(case["hit_at_1"] for case in cases) / n,
        "hit_at_3": sum(case["hit_at_3"] for case in cases) / n,
        "mrr": sum(case["mrr"] for case in cases) / n,
        "query_s": timing_summary(timings),
        "misses": [
            {
                "query": case["query"],
                "expected": case["expected"],
                "hits": case["hits"],
            }
            for case in cases
            if not case["hit_at_3"]
        ],
    }


def timed(fn: Callable):
    start = time.perf_counter()
    result = fn()
    return time.perf_counter() - start, result


def timing_summary(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean": 0.0, "median": 0.0, "min": 0.0, "max": 0.0}
    return {
        "mean": statistics.fmean(values),
        "median": statistics.median(values),
        "min": min(values),
        "max": max(values),
    }


def print_report(payload: dict) -> None:
    print(f"Repo: {payload['root']}")
    print(f"Suite: {payload['suite']} ({len(payload['cases'])} labeled queries)")
    for provider in payload["providers"]:
        print(f"\nProvider: {provider['provider']} cache={provider['encoder_cache_size']}")
        for name in ["kg", "keyword", "flat_vector"]:
            summary = provider[name]
            print(
                f"  {name:12} build={summary['build_s']:.3f}s "
                f"hit@1={summary['hit_at_1']:.2f} hit@3={summary['hit_at_3']:.2f} "
                f"mrr={summary['mrr']:.2f} qmean={summary['query_s']['mean']:.4f}s"
            )
            if summary["misses"]:
                print(f"    misses={len(summary['misses'])}")
                for miss in summary["misses"][:2]:
                    print(f"      - {miss['query']!r} -> {miss['hits'][:2]}")


if __name__ == "__main__":
    raise SystemExit(main())
