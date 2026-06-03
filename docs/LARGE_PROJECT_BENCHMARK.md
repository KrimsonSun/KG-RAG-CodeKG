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
| `microsoft/vscode` | 12920 | 51644 nodes / 78520 edges | 16.92s | 1.80s | 2.78s | 7.45s | 0.250s |
| `django/django` | 3814 | 45855 nodes / 74846 edges | 14.20s | 0.90s | 3.50s | 1.49s | 0.053s |

## Baseline Comparison

Lower is better.

| Workload | KG vs Keyword Query | KG vs Flat Query | What It Means |
| --- | ---: | ---: | --- |
| `microsoft/vscode` | KG is 2.68x faster | KG is 11.1x slower | KG scales better than lexical chunks for this huge TS/JS repo, but flat chunk lookup is still much faster. |
| `django/django` | KG is 2.35x slower | KG is 66.0x slower | Python graph extraction creates many typed nodes; query needs an inverted index/path routing before large Python repos feel good. |

Build/index comparison:

| Workload | KG Cold Index | KG Warm Incremental | Keyword Build | Flat Build |
| --- | ---: | ---: | ---: | ---: |
| `microsoft/vscode` | 16.92s | 1.80s | 0.99s | 16.26s |
| `django/django` | 14.20s | 0.90s | 0.36s | 3.17s |

## Interpretation

- Cold indexing is acceptable for a background job on large repos, but not something the extension should block the UI on.
- Warm incremental indexing is usable: under 2 seconds for VS Code and under 1 second for Django when no files changed.
- KG query is now the bottleneck on large graphs. It is still faster than keyword chunks on VS Code, but slower than keyword chunks on Django and much slower than flat vector chunks.
- Flat vector chunks are fastest for raw nearest-chunk lookup, but they do not expose typed nodes, source symbol identity, or graph expansion.
- Large project UX should default to background indexing plus cached/incremental graph exports, not foreground blocking commands.

## Follow-Up Optimizations

- Add an inverted lexical index or persisted token cache so query prefiltering does not scan every graph node.
- Add a top-level `--skip-baselines` option for fast large-repo KG-only checks. This is already available in the benchmark script.
- Add repo-size warnings in the VS Code sidebar when graph size exceeds a few tens of thousands of nodes.
- Consider graph sharding by path/package for monorepos so query can first route to likely subtrees.
- Add quality metrics next: labeled expected files/symbols, hit@k, MRR, and query categories.
