# Repo Memory Performance Notes

This snapshot tracks local, offline performance for the VS Code repo-memory plugin path. It is meant to guide release-readiness decisions rather than replace a full benchmark suite.

For competitor-grade workload results, see [COMPETITIVE_BENCHMARK.md](COMPETITIVE_BENCHMARK.md). For large open-source project results, see [LARGE_PROJECT_BENCHMARK.md](LARGE_PROJECT_BENCHMARK.md). For structurally different repositories and token/memory footprint, see [STRUCTURAL_STRESS_BENCHMARK.md](STRUCTURAL_STRESS_BENCHMARK.md).

## Current Benchmark

Command:

```bash
PYTHONPATH=src python -m scripts.benchmark_repo_memory . cache/bench_repos/vscode-extension-samples --json --out cache/repo_memory_benchmark.json
```

Tested repos:

| Repo | Files Indexed | Graph | Cold Index | Warm Incremental | KG Query Mean | Keyword Query Mean | Flat Query Mean |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `KG-RAG-CodeKG` | 44 | 459 nodes / 1646 edges | 0.14s | 0.008s | 0.027s | 0.011s | 0.0004s |
| `microsoft/vscode-extension-samples` | 962 | 1543 nodes / 2286 edges | 0.27s | 0.051s | 0.075s | 0.045s | 0.0018s |

Interpretation:

- Cold indexing is now fast enough for an interactive extension flow on small and medium VS Code-style repositories.
- Warm incremental indexing is effectively instant for the current tested scale because unchanged files are detected through the manifest.
- Flat vector chunk search is still the fastest raw query path, but it does not return typed nodes, file/symbol structure, or graph expansion.
- KG query is heavier than flat chunks because it scores graph nodes and returns a subgraph, but it stays below 100ms on the official VS Code samples benchmark.
- Benchmark output now includes approximate memory/token footprint: graph pickle size, agent export estimated tokens, and per-query payload estimated tokens.
- Query responses now default to an approximate `12k` JSON-token budget, with `80` subgraph nodes and `160` edges as secondary safety rails. Agents can raise or lower the budget per request.

## Optimizations Applied

- JS/TS call attribution now precomputes symbol offsets once per file and uses binary search for the nearest caller. This removed the previous repeated full-file scan hotspot.
- Incremental indexing now extracts changed files in a batch instead of invoking extraction once per file. This avoids repeated full repository walks during a first-time incremental index.
- Single-file extraction no longer scans the whole repository when cross-file edges are disabled.
- `KGService.query()` no longer runs retrieval twice for the same query.
- Graph retrieval caches per-query node token sets so lexical prefiltering and final scoring do not tokenize the same fields repeatedly.
- Agent/API payloads hide internal lexical-index metadata and truncate long descriptions/metadata strings.
- File-node descriptions cap previews by character count, so one-line generated JSON files cannot dominate graph storage or query payloads.
- MCP/HTTP/CLI query surfaces expose `max_payload_tokens`, `max_subgraph_nodes`, and `max_subgraph_edges` controls for agent-specific context budgets.
- Query hits and returned subgraphs are packed against the same estimated-token budget, so top hits cannot silently exceed the context budget while the subgraph is trimmed.
- The graph now stores an adjacency index for faster local expansion and induced-subgraph construction.
- Query stopwords such as `where`, `is`, and `are` are filtered before lexical prefiltering. On the Django stress query set, this reduced KG query mean from roughly `0.25s` to `0.14s` and median from roughly `0.31s` to `0.055s`.

## Next Optimization Targets

- Add a stat-aware manifest with file size and mtime so warm incremental indexing can skip hashing definitely unchanged files.
- Persist node token sets or build a small inverted index during graph export to reduce KG query latency on larger repos.
- Run indexing in the VS Code extension as a background job with progress events, so cold index never blocks sidebar interaction.
- Add a graph-size guardrail for huge monorepos: limit default indexed extensions, surface ignored directories, and let users opt in to expensive paths.
- Virtualize the Graph Explorer webview if node counts grow past a few thousand, otherwise canvas/sidebar rendering can become the next bottleneck.
- Improve lexical-index candidate ranking by token frequency to reduce large-repo query tail latency. Django still had a `0.49s` max query despite the mean/median improvement.
