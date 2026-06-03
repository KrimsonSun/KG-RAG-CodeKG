# Structural Stress Benchmark

This benchmark tests repositories with different shapes, not just different sizes. Token estimates are approximate (`chars / 4`) and are meant for comparing workloads, not exact billing.

## Workloads

| Repo | Shape | Current Support Fit |
| --- | --- | --- |
| `facebook/react` | Large JS library with many fixtures and tests | Good JS/TS coverage, but fixtures inflate graph/export size |
| `elastic/elasticsearch` | Very large Java monorepo | Supported, but graph size explodes |
| `kubernetes/kubernetes` | Go/YAML monorepo with huge generated API specs | Go symbols unsupported; YAML/JSON/docs are indexed |
| `rails/rails` | Ruby web framework | Ruby symbols unsupported; docs/YAML/JS are indexed |

Command shape:

```bash
PYTHONPATH=src python -m scripts.benchmark_repo_memory <repo> \
  --query "where is configuration loaded" \
  --query "where are tests defined" \
  --query "where are commands registered" \
  --query "where are HTTP requests routed" \
  --query "where is state or cache stored"
```

## KG + Memory Footprint

| Repo | Indexed Files | Graph | Cold Index | Warm Index | KG Query | Pickle Size | Export Tokens | Query Tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `facebook/react` | 6417 | 22087 nodes / 34335 edges | 5.90s | 0.71s | 0.042s | 134 MiB | 12.0M | 7.7k avg |
| `elastic/elasticsearch` | 37630 | 412320 nodes / 1262397 edges | 158.0s | 25.6s | 2.39s | 3172 MiB | 453.5M | 10.3k avg |
| `kubernetes/kubernetes` | 8180 | 8246 nodes / 8275 edges | 2.57s | 0.64s | 0.017s | 61.9 MiB | 5.0M | 62.1k avg |
| `rails/rails` | 414 | 908 nodes / 1625 edges | 0.30s | 0.058s | 0.0016s | 6.0 MiB | 0.55M | 5.8k avg |

## Baseline Comparison

Full baseline was run for React, Kubernetes, and Rails. Elasticsearch is intentionally excluded from full baseline here because KG-only already produced a 3.17 GiB graph and took several minutes; full flat-vector baseline is not suitable for routine development on that workload.

| Repo | KG Query | Keyword Query | Flat Query | KG vs Keyword | KG vs Flat |
| --- | ---: | ---: | ---: | ---: | ---: |
| `facebook/react` | 0.042s | 1.46s | 0.081s | 35.1x faster | 2.0x faster |
| `kubernetes/kubernetes` | 0.017s | 3.48s | 0.117s | 209.6x faster | 7.1x faster |
| `rails/rails` | 0.0018s | 0.243s | 0.0070s | 135.0x faster | 3.9x faster |

## Weaknesses Found

- `elastic/elasticsearch` exposes the biggest scaling weakness: Java symbol extraction can create hundreds of thousands of nodes and over a million edges. The current pickle graph becomes multi-GB and the full agent export is hundreds of millions of estimated tokens.
- `kubernetes/kubernetes` exposes a language coverage weakness: because Go symbols are not extracted yet, the graph is mostly YAML/JSON/docs. Query is fast, but it misses the actual Go architecture.
- `rails/rails` exposes the same language coverage weakness for Ruby: the benchmark looks fast because most Ruby source is ignored.
- `kubernetes/kubernetes` also exposed query-payload risk: one query produced a very large subgraph payload, with max estimated query tokens around 290k before payload budgeting.
- Full agent export is not viable for large repos. Even React is roughly 12M estimated export tokens, and Elasticsearch is roughly 453M. Agents need targeted graph slices, not full graph dumps.

## Fixes Applied After This Run

- API, HTTP, MCP, and CLI query paths now default to an approximate `12k` JSON-token response budget, with `80` returned subgraph nodes and `160` returned edges as secondary safety rails.
- Query payloads now truncate long node descriptions and metadata fields before returning them to agents.
- Query hits and returned subgraph context are packed against the same budget, so top hits cannot silently exceed the budget while the subgraph is trimmed.
- Agent-readable `nodes.jsonl` / `edges.jsonl` export now hides internal lexical-index metadata and truncates long descriptions/metadata fields.
- File-node descriptions now cap previews by character count, so one-line generated JSON/OpenAPI files no longer dominate graph storage or response payloads.
- Query stopword filtering reduces large-repo lexical prefilter noise. On Django, KG query mean improved from roughly `0.25s` to `0.14s`, and median improved from roughly `0.31s` to `0.055s`.

Kubernetes spot-check after this fix:

| Repo | KG Query | Pickle Size | Export Tokens | Query Tokens |
| --- | ---: | ---: | ---: | ---: |
| `kubernetes/kubernetes` | 0.020s | 60.9 MiB | 4.79M | 5.0k avg / 6.0k max |
| `kubernetes/kubernetes` at `4k` budget | 0.013s | 60.9 MiB | 4.79M | 3.7k avg / 3.8k max |

## Recommended Fixes

- Add language extractors for Go and Ruby before treating Kubernetes/Rails numbers as meaningful code understanding benchmarks.
- Add graph sharding by path/package/module and export only relevant shards for an agent request.
- Replace the coarse `chars / 4` estimate with tokenizer-aware response packing when a provider tokenizer is available.
- Add file/node caps and warnings in the VS Code sidebar when a repo crosses thresholds such as 50k nodes, 500k edges, or 100M export-token estimate.
- For Java monorepos, reduce edge fanout and consider indexing only production code by default, with tests/docs opt-in.
- Improve lexical-index candidate ranking by token frequency to reduce tail latency on Python-heavy repos such as Django.
