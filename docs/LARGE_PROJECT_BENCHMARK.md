# Large Project Benchmark Snapshot

This benchmark tests Adaptive KG on genuinely large open-source repositories. It is intended to answer whether the repo-memory plugin remains usable beyond small extension projects.

Command:

```bash
PYTHONPATH=src python -m scripts.benchmark_repo_memory \
  cache/bench_repos/vscode \
  cache/bench_repos/django \
  --json \
  --out cache/large_project_benchmark.json
```

## Results

| Workload | Files Indexed | Graph Size | Cold KG Index | Warm Incremental | KG Query Mean | Keyword Query Mean | Flat Query Mean |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `microsoft/vscode` | 12920 | 51644 nodes / 78520 edges | 21.02s | 2.38s | 0.171s | 7.45s | 0.250s |
| `django/django` | 3814 | 45855 nodes / 74846 edges | 17.68s | 1.31s | 0.168s | 1.49s | 0.053s |

## Baseline Comparison

Lower is better.

| Workload | KG vs Keyword Query | KG vs Flat Query | What It Means |
| --- | ---: | ---: | --- |
| `microsoft/vscode` | KG is 43.6x faster | KG is 1.5x faster | KG is now faster than both baselines on this huge TS/JS repo while returning graph context. |
| `django/django` | KG is 8.9x faster | KG is 3.2x slower | Django was slow before because query-time tokenization scanned the full Python graph; lexical caching fixed most of it, but flat chunks are still faster raw lookup. |

Build/index comparison:

| Workload | KG Cold Index | KG Warm Incremental | Keyword Build | Flat Build |
| --- | ---: | ---: | ---: | ---: |
| `microsoft/vscode` | 21.02s | 2.38s | 0.99s | 16.26s |
| `django/django` | 17.68s | 1.31s | 0.36s | 3.17s |

## Interpretation

- Cold indexing is acceptable for a background job on large repos, but not something the extension should block the UI on.
- Warm incremental indexing is usable for background refreshes: about 2.4 seconds for VS Code and 1.3 seconds for Django when no files changed.
- KG query is no longer the main bottleneck on these large graphs after lexical token caching, a lightweight lexical inverted index, and graph load caching.
- Flat vector chunks remain fastest on Django raw lookup, but they do not expose typed nodes, source symbol identity, or graph expansion.
- Large project UX should default to background indexing plus cached/incremental graph exports, not foreground blocking commands.

## Follow-Up Optimizations

- Reduce the new index-time overhead from persisted lexical tokens and the lexical inverted index.
- Add a top-level `--skip-baselines` option for fast large-repo KG-only checks. This is already available in the benchmark script.
- Add repo-size warnings in the VS Code sidebar when graph size exceeds a few tens of thousands of nodes.
- Consider graph sharding by path/package for monorepos so query can first route to likely subtrees.
- Add quality metrics next: labeled expected files/symbols, hit@k, MRR, and query categories.
