# Competitive Benchmark Snapshot

This is a development benchmark, not a public marketing claim. The goal is to answer: if this repo-memory plugin is pointed at real AI coding extension codebases, does indexing stay interactive, and what does the graph path buy over simpler retrieval baselines?

For larger open-source repository stress tests, see [LARGE_PROJECT_BENCHMARK.md](LARGE_PROJECT_BENCHMARK.md).

## What Was Measured

The benchmark compares three local retrieval/indexing shapes:

| Path | What it Represents | Strength | Limitation |
| --- | --- | --- | --- |
| Adaptive KG | This project: typed file/symbol/module graph plus subgraph retrieval | Returns model-readable structure and relationships | Slower than pure chunk vector lookup |
| Keyword chunks | Simple lexical chunk retrieval baseline | Cheap to build | No symbol graph, often returns broad docs/chunks |
| Flat vector chunks | Hash-vector chunk baseline | Very fast query path | No relationships, no graph expansion, weak semantic model |

The benchmark does not directly measure Cursor, Cody, Continue, or Cline runtime retrieval internals. Those systems do not expose a common local benchmark interface, and some are closed source. Instead, Continue and Cline are used as realistic competitor-grade repository workloads.

Command:

```bash
PYTHONPATH=src python -m scripts.benchmark_repo_memory \
  . \
  cache/bench_repos/vscode-extension-samples-fresh \
  cache/bench_repos/continue \
  cache/bench_repos/cline \
  --json \
  --out cache/competitive_benchmark.json
```

## Our Result

Our plugin on its own repository:

| Repo | Files Indexed | Graph Size | Cold KG Index | Warm Incremental | KG Query Mean | Keyword Query Mean | Flat Query Mean |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `KG-RAG-CodeKG` | 44 | 459 nodes / 1646 edges | 0.14s | 0.009s | 0.027s | 0.012s | 0.0004s |

This means the extension's own repo-memory graph is effectively instant for local development: cold indexing is well under one second, warm incremental is about 9ms, and KG query is about 27ms.

## Competitor-Grade Workloads

All rows below are still measured with Adaptive KG. Continue and Cline are used as realistic AI-coding-extension codebases, not as measured runtime retrieval engines.

| Workload | Files Indexed | Graph Size | Cold KG Index | Warm Incremental | KG Query Mean | Keyword Query Mean | Flat Query Mean |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `microsoft/vscode-extension-samples` | 962 | 1543 nodes / 2286 edges | 0.28s | 0.051s | 0.077s | 0.045s | 0.0017s |
| `ContinueDotDev/continue` | 2276 | 8174 nodes / 13747 edges | 2.68s | 0.227s | 0.018s | 0.600s | 0.025s |
| `cline/cline` | 2915 | 12871 nodes / 24749 edges | 3.81s | 0.380s | 0.022s | 0.775s | 0.033s |

## Baseline Comparison

This is the direct comparison that matters for development. Lower is better.

| Workload | KG vs Keyword Query | KG vs Flat Query | What It Means |
| --- | ---: | ---: | --- |
| `ContinueDotDev/continue` | KG is 33.5x faster | KG is 1.4x faster | The lexical index plus graph cache makes KG faster than both local baselines while still returning typed graph context. |
| `cline/cline` | KG is 34.8x faster | KG is 1.5x faster | KG is now faster than raw flat chunks on this workload, with richer symbol/source results. |

Build/index comparison:

| Workload | KG Cold Index | KG Warm Incremental | Keyword Build | Flat Build |
| --- | ---: | ---: | ---: | ---: |
| `ContinueDotDev/continue` | 2.68s | 0.227s | 0.091s | 1.33s |
| `cline/cline` | 3.81s | 0.380s | 0.116s | 1.68s |

## Interpretation

- Indexing is already acceptable for interactive developer use on real AI-coding-extension repos: under 3 seconds cold on the largest tested workload and under 0.31 seconds when unchanged.
- KG query is now faster than both local baselines on the Continue and Cline workloads.
- The product tradeoff is clearer after optimization: Adaptive KG has a higher build/index cost than keyword chunks, but query can be faster while returning typed symbols, source locations, graph neighbors, and an inspectable repo-memory export.
- The benchmark currently measures latency and retrieval shape, not answer quality. A proper quality benchmark should add labeled queries with expected files/symbols and compute hit@k / MRR.

## Product Comparison

| Product Direction | Typical Focus | Gap This Plugin Can Target |
| --- | --- | --- |
| Cursor-style IDE assistant | Integrated editing, chat, background context | Local inspectable graph memory and exportable agent protocol |
| Continue-style open assistant | Model/provider flexibility, IDE integration | Persistent typed repo memory instead of only immediate codebase context |
| Cline-style agent | Autonomous tool use, task execution, MCP friendliness | Visual repo graph and memory layer that can be shared across agents |
| Sourcegraph Cody-style context | Search/codebase context at scale | Local-first, repo-private, lightweight extension path |

## Should End Users See This Benchmark Tool?

Not yet. Keep it as a developer tool.

Reasons:

- It is useful while developing because it catches regressions in cold indexing, warm incremental indexing, and query latency.
- It helps compare retrieval strategies before adding heavier embeddings or LLM calls.
- It is too technical for normal users and could confuse the product story if surfaced in the extension UI.
- A user-facing version should become a simple "Repo Health / Index Stats" panel, not a raw benchmark runner.

The benchmark script should stay in the repo because it is the easiest way to avoid performance drift while building the extension.
