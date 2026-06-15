# Adaptive KG-RAG

Local-first knowledge graph memory for coding agents.

Adaptive KG-RAG turns a code repository into a typed, inspectable repo memory
that agents can query through MCP, CLI, HTTP, or the VS Code extension. The
goal is simple: before an agent reads half your repository into context, let it
ask a compact graph where the relevant files, symbols, imports, calls, tests,
and project notes live.

简短地说：这是一个给 coding agent 用的本地仓库记忆层。它不是替代 IDE 文件树，
而是帮助模型先看结构化 repo graph，再按需打开真正必要的源码片段，从而减少上下文
浪费和长上下文干扰。

> Public beta. The default mode is offline Hash/KG retrieval with no API key.
> Optional embedding providers can be enabled for quality experiments.

![Adaptive KG-RAG overview](assets/adaptive-kg-overview.png)

## Why This Exists

Modern coding agents are powerful, but repo context is still expensive and easy
to misuse. Three common strategies all have tradeoffs:

| Approach | What Happens | Main Problem |
| --- | --- | --- |
| Direct LLM context stuffing | Push many files or a generated repo map into the model | High token cost, duplicated context, long-context distraction |
| Flat RAG | Chunk files and retrieve text snippets | Fast and simple, but weak at code structure and dependency reasoning |
| Adaptive KG-RAG | Build a typed graph and retrieve budgeted subgraphs | More indexing work, but returns source locations plus relationships |

Adaptive KG-RAG focuses on the third path. It stores repository facts as graph
nodes and edges, then exposes targeted graph slices to the agent. The agent can
start with `adaptive_kg_status` and `adaptive_kg_query`, then open direct source
files only when graph evidence is missing or needs verification.

这个设计的重点不是“把整个仓库塞进 100M context”，而是让模型知道自己应该去哪里看。
大上下文也会被相似文件、重复子项目和生成产物干扰；repo memory 的价值在于先做
定位和结构压缩。

## Current Features

- VS Code beta extension with sidebar status, graph explorer, indexing, query,
  MCP setup, uninstall, pending updates, and graph audit prompt generation.
- Stdio MCP server for Codex, Claude Code, Cursor, Antigravity, Kimi, and other
  MCP-capable coding agents.
- Static symbol/edge extraction for Python, JavaScript/TypeScript, Java, and
  C/C++ (functions, structs/unions/enums, typedefs, macros, `#include` edges,
  intra-file calls).
- Hybrid retrieval: graph search blends dense (vector) and sparse (lexical)
  scoring, then expands the subgraph; it falls back to flat vector chunk RAG
  when the graph is empty or low-confidence.
- CLI for indexing, querying, status checks, stale-path deletion, and pending
  update review.
- Optional local HTTP API for editor/provider integrations.
- Agent-readable export under `.adaptive_kg/` with `nodes.jsonl`,
  `edges.jsonl`, `MANIFEST.md`, `AGENT_PROTOCOL.md`, and ignored artifact notes.
- Offline deterministic hashing encoder by default; optional **local semantic
  embeddings via sentence-transformers** (MiniLM) with graceful fallback, plus
  OpenAI, Gemini, and OpenRouter/OpenAI-compatible API backends.
- Ignore rules for generated artifacts, caches, build outputs, result folders,
  and repo-specific noise.
- MIT license.

## Install The VS Code Extension

Most users should start here.

### Option A: Install A Local VSIX

Download the VSIX from a GitHub Release, then install it:

```bash
code --install-extension adaptive-kg-rag-0.1.0.vsix --force
```

If you want to rebuild the VSIX from source first:

```bash
python scripts/package_vscode_extension.py --out dist/adaptive-kg-rag-0.1.0.vsix
code --install-extension dist/adaptive-kg-rag-0.1.0.vsix --force
```

### Option B: Install From Marketplace

After the extension is published, users can install it from the VS Code
Extensions view by searching for the extension name, or from the command line:

```bash
code --install-extension YijunSun.adaptive-kg-rag
```

The Marketplace publisher id is `YijunSun`.

## Developer Quick Start

Install from source:

```bash
git clone <your-fork-or-this-repo-url>
cd KG-RAG-CodeKG
python -m pip install -e .[dev]
pytest tests/ -q
```

Index and query a repository:

```bash
adaptive-kg-code index .
adaptive-kg-code status .
adaptive-kg-code query . "where is MCP implemented"
adaptive-kg-code pending-updates .
```

Run the MCP server for the current repository:

```bash
adaptive-kg-mcp --root .
```

Run the local HTTP API:

```bash
adaptive-kg-code serve --host 127.0.0.1 --port 8765
```

## VS Code Usage

The extension is the easiest way to try the product loop.

1. Open a repository in VS Code.
2. Use the Adaptive KG icon in the activity bar.
3. Run `Index Workspace` or `Rebuild Graph`.
4. Use `Configure Agent MCP` to connect Codex, Claude Code, Cursor, or
   Antigravity.
5. Restart the selected agent or open a new agent session so the MCP tools are
   discovered.

The sidebar shows:

- current project name and root
- graph readiness and agent export readiness
- detected MCP configuration targets
- node and edge counts
- pending agent updates
- graph/export storage footprint
- approximate export token footprint against a 100M-token context window

The extension writes managed instruction blocks for selected agents:

| Agent | MCP Config | Managed Instruction File |
| --- | --- | --- |
| Codex | `~/.codex/config.toml` | `AGENTS.md` |
| Claude Code | `.mcp.json` | `CLAUDE.md` |
| Cursor | `~/.cursor/mcp.json` | `.cursor/rules/adaptive-kg-rag.mdc` |
| Antigravity | `~/.gemini/antigravity/mcp_config.json` | `GEMINI.md` |

Use `Adaptive KG: Uninstall Agent MCP` to remove the managed MCP entry and the
managed instruction block from one target or all configured targets. This is
important because agent-level instructions are powerful: they tell the agent to
prefer graph queries before broad source reads.

## Publish To The VS Code Marketplace

The official publishing path uses `vsce`, the VS Code extension publishing CLI.
Before publishing, update the extension metadata in `vscode-extension/package.json`:

- `publisher`
- `name`
- `displayName`
- `description`
- `version`
- icon and gallery assets if you want a polished Marketplace page

Then publish:

```bash
cd vscode-extension
npm install -g @vscode/vsce
vsce package
vsce publish
```

If this is your first Marketplace extension:

1. Create a publisher in the Visual Studio Marketplace publishing portal.
2. Create an Azure DevOps Personal Access Token with Marketplace publishing
   permission, or follow Microsoft's newer Entra-token guidance if available.
3. Run `vsce login <publisher>` and paste the token when prompted.
4. Run `vsce publish`.

Each published update must increase `version` in `package.json`.

Official references:

- [VS Code: Publishing Extensions](https://code.visualstudio.com/api/working-with-extensions/publishing-extension)
- [VS Code: Extension Marketplace](https://code.visualstudio.com/docs/editor/extension-marketplace)

## MCP Workflow

When MCP is available, Adaptive KG-RAG does not need your model API key. The
host agent keeps using its own account, subscription, model routing, and
permission flow. Adaptive KG only exposes local repo-memory tools.

Recommended agent behavior:

1. Call `adaptive_kg_status` before repository-understanding or planning tasks.
2. If the graph is missing or stale, call `adaptive_kg_index`.
3. Use `adaptive_kg_query` for compact graph context.
4. Open direct source files only after the graph identifies likely paths.
5. If graph evidence is incomplete or contradicted by source, say so and fall
   back to direct code search.
6. Use `adaptive_kg_propose_update` for agent-discovered facts instead of
   editing generated graph files.

MCP tools exposed today:

- `adaptive_kg_index`
- `adaptive_kg_query`
- `adaptive_kg_delete_path`
- `adaptive_kg_propose_update`
- `adaptive_kg_summary`
- `adaptive_kg_status`
- `adaptive_kg_pending_updates`

## What Gets Indexed

Adaptive KG-RAG builds a typed graph rather than a flat chunk store.

Common node types:

- `File`
- `Symbol`
- `Module`
- `Test`
- `Bug`
- `Decision`
- `Invariant`
- `Commit`
- review findings and agent memory entities

Common edge types:

- `defines`
- `imports`
- `calls`
- `tests`
- `covers`
- `depends_on`
- `fixes`
- `constrains`
- `related_to`

This graph is exported into `.adaptive_kg/`:

```text
.adaptive_kg/
  graph.pkl
  nodes.jsonl
  edges.jsonl
  manifest.json
  MANIFEST.md
  AGENT_PROTOCOL.md
  IGNORED_ARTIFACTS.md
  pending_updates.jsonl
```

Generated graph files are machine state. Do not hand-edit them. If an agent
discovers a useful fact, it should propose an update into `pending_updates.jsonl`
so a human or validator can review it.

## Ignore Rules And Artifacts

Generated files and result artifacts should not pollute the main code graph.
Adaptive KG-RAG ignores common heavy/noisy paths by default, including:

- `.adaptive_kg/`
- `.next/`
- `.turbo/`
- `node_modules/`
- `.venv/`
- `dist/`
- `build/`
- `coverage/`
- `cache/`
- `logs/`
- `out/`
- `output/`
- `outputs/`
- `results/`

For repo-specific rules, copy the example file:

```bash
cp .adaptive_kgignore.example .adaptive_kgignore
```

Ignored result folders are not completely hidden from agents. The export writes
`.adaptive_kg/IGNORED_ARTIFACTS.md` so an agent can still discover where result
artifacts, reports, builds, or experiment outputs live when the user explicitly
asks about them.

## Embeddings And Default Mode

The default encoder is deterministic hashing. It is intentionally boring:
offline, stable, cheap, and good enough for many small and medium repositories.
This means the project is usable without API keys and without a GPU.

Optional embedding providers can improve fuzzy semantic retrieval, but they are
not required for MCP mode:

For code, the graph's edge structure (calls, imports, includes) carries most of
the retrieval signal, so the local providers are usually the right default; API
embeddings mainly help fuzzy natural-language queries. **Privacy:** `hashing`
and `sentence-transformers` run entirely on your machine; the API providers send
code snippets to a third party and are subject to its rate limits.

```bash
# Default local mode (offline, deterministic, private)
ADAPTIVE_KG_EMBEDDING_PROVIDER=hashing

# Local semantic embeddings (free, private; needs `pip install -e .[embed]`)
ADAPTIVE_KG_EMBEDDING_PROVIDER=sentence-transformers
ADAPTIVE_KG_EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2

# OpenAI embeddings
ADAPTIVE_KG_EMBEDDING_PROVIDER=openai
OPENAI_API_KEY=...
ADAPTIVE_KG_EMBEDDING_MODEL=text-embedding-3-small

# Gemini embeddings
ADAPTIVE_KG_EMBEDDING_PROVIDER=gemini
GEMINI_API_KEY=...
ADAPTIVE_KG_EMBEDDING_MODEL=gemini-embedding-001

# OpenRouter or another OpenAI-compatible embeddings endpoint
ADAPTIVE_KG_EMBEDDING_PROVIDER=openrouter
OPENROUTER_API_KEY=...

ADAPTIVE_KG_EMBEDDING_PROVIDER=custom
KG_RAG_BASE_URL=https://your-openai-compatible-endpoint/v1
KG_RAG_API_KEY=...
KG_RAG_EMBEDDING_MODEL=...
```

If you change embedding models, rebuild the graph. Different embedding models
can produce incompatible vector spaces or dimensions. The safe product behavior
is to warn the user and offer a full rebuild rather than mixing unrelated
vectors in one graph.

这点很重要：Codex/Claude/Cursor 的聊天订阅不等于 embedding API。默认 hashing
模式不需要额外服务；质量模式才需要单独的 embedding provider 或本地 embedding 模型。

## Technical Architecture

```text
Repository
  -> ignore rules
  -> language/index extractors
  -> typed nodes and edges
  -> node memory with adaptive vector updates
  -> graph pickle plus JSONL/Markdown export
  -> CLI / MCP / HTTP / VS Code
  -> coding agent queries targeted graph slices
```

Key design choices:

- Local-first storage. Graph state lives inside the repository under
  `.adaptive_kg/`.
- Inspectable memory. Agents and users can inspect JSONL and Markdown exports.
- Budgeted retrieval. Query responses are packed against an approximate token
  budget, with node and edge limits as secondary guardrails.
- Adaptive node memory. Repeated observations update node vectors with
  variance-aware adaptive EMA instead of blindly replacing old memory.
- Hybrid retrieval. Queries combine deterministic code-token matching, lexical
  candidates, lightweight vector similarity, and graph expansion.
- Agent-verifiable updates. Generated graph state stays separate from proposed
  agent memory updates.

### Adaptive Node Memory

Each graph node stores a `NodeMemory` vector and update statistics:

- observation count
- variance EMA
- last salience signal
- confidence-aware update strength

The update rule is:

```text
alpha_eff = base_alpha(n_obs)
            * surprise_factor(diff_sq, var_ema, n_obs)
            * emotion_boost(salience)
            * confidence_factor(confidence)
```

Early observations move quickly. Stable nodes become harder to perturb. Noisy
updates are damped. Genuine distribution shifts can still wake the memory up.

这里的 "adaptive embedding" 不是说现在已经训练了一个专属模型，而是指图节点记忆的
在线更新机制。embedding backend 可以替换，但图结构和更新协议不需要重写。

## Benchmarks

These numbers are development snapshots, not final marketing claims. They are
useful because they show where the approach is already practical and where it
breaks.

### Competitive-Grade Workloads

Measured with Adaptive KG on real AI-coding-extension repositories:

| Workload | Files | Graph Size | Cold Index | Warm Index | KG Query | Keyword Query | Flat Query |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `KG-RAG-CodeKG` | 44 | 459 nodes / 1646 edges | 0.14s | 0.009s | 0.027s | 0.012s | 0.0004s |
| `vscode-extension-samples` | 962 | 1543 nodes / 2286 edges | 0.28s | 0.051s | 0.077s | 0.045s | 0.0017s |
| `ContinueDotDev/continue` | 2276 | 8174 nodes / 13747 edges | 2.68s | 0.227s | 0.018s | 0.600s | 0.025s |
| `cline/cline` | 2915 | 12871 nodes / 24749 edges | 3.81s | 0.380s | 0.022s | 0.775s | 0.033s |

Interpretation:

- Cold indexing is interactive for medium AI-extension codebases.
- Warm incremental indexing is fast enough for background refreshes.
- KG query can beat keyword retrieval by a large margin while returning typed
  structure rather than only chunks.
- Flat retrieval can be faster in raw lookup, but it does not expose symbol
  identity, dependency edges, or graph neighborhoods.

### Large Project Stress Tests

| Workload | Files | Graph Size | Cold Index | Warm Index | KG Query | Keyword Query | Flat Query |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `microsoft/vscode` | 12920 | 51644 nodes / 78520 edges | 21.02s | 2.38s | 0.171s | 7.45s | 0.250s |
| `django/django` | 3814 | 45855 nodes / 74846 edges | 17.68s | 1.31s | 0.168s | 1.49s | 0.053s |

Additional structural stress tests found important weaknesses:

- Very large Java monorepos can create huge graphs and need sharding/fanout
  control.
- Go and Ruby need better symbol extractors before Kubernetes/Rails benchmarks
  should be treated as true code-understanding results.
- Full agent export is not viable for large repos; targeted graph slices are
  the intended path.
- Repositories with duplicated sibling subprojects are harder than uniformly
  structured large repositories.

### Detail Reasoning Snapshot

On a cleaned AutoArxiv-style project with precise graph-derived questions:

| System | Success | Evidence Recall | Symbol Recall | Mean Query Time | Mean Tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Adaptive KG | 72.5% | 72.5% | 82.5% | 0.011s | 9903 |
| Keyword chunks | 62.5% | 62.5% | 63.8% | 0.075s | 1895 |
| Flat hash vectors | 35.0% | 35.0% | 41.3% | 0.002s | 1875 |

With an LLM answering 8 precise cases on the same project:

| Context Strategy | Success | Estimated Prompt Tokens |
| --- | ---: | ---: |
| Adaptive KG context | 75.0% | 58k |
| Full repo stuffed context | 62.5% | 332k |

Why not 100%? The hardest failures came from duplicated sibling subprojects,
same-name symbols, and benchmark labels that treated one path as the only
correct answer even when another sibling path looked semantically plausible.
This is now a known evaluation target: namespace-aware retrieval and multi-gold
benchmark labels are needed.

More details:

- [Competitive Benchmark](docs/COMPETITIVE_BENCHMARK.md)
- [Large Project Benchmark](docs/LARGE_PROJECT_BENCHMARK.md)
- [Structural Stress Benchmark](docs/STRUCTURAL_STRESS_BENCHMARK.md)

## API

Start the API:

```bash
adaptive-kg-code serve --host 127.0.0.1 --port 8765
```

Important endpoints:

- `POST /v1/index`
- `POST /v1/query`
- `POST /v1/delete_path`
- `POST /v1/propose_update`
- `POST /v1/summary`
- `POST /v1/status`
- `POST /v1/pending_updates`

Example query:

```json
{
  "root": "/path/to/repo",
  "query": "where are markdown links resolved",
  "top_k": 8,
  "hops": 1,
  "ensure_indexed": true,
  "max_payload_tokens": 12000
}
```

See [API And Integrations](docs/API_AND_INTEGRATIONS.md).

## Security And Privacy

- Default indexing and querying are local.
- `.env` is ignored by git.
- `.adaptive_kg/` is generated local state and should not be committed unless
  you intentionally want to publish graph exports.
- MCP mode does not require Adaptive KG to collect model API keys.
- Direct provider evaluation scripts require explicit user-provided API keys.
- The extension writes managed MCP/instruction blocks only for the selected
  agent target and includes an uninstall command.

See [SECURITY.md](SECURITY.md).

## Known Limitations

This is an early beta. Important limitations:

- Go and Ruby coverage is currently weak compared with Python, JavaScript,
  TypeScript, and Java-oriented extraction.
- Very large monorepos need sharding and better fanout control.
- Similar sibling subprojects can confuse retrieval unless queries include
  owner/path context.
- Token estimates are approximate.
- The benchmark suite is still a developer tool, not a polished product metric.
- Optional real embedding providers need more quality/cost evaluation.

See [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## Roadmap

Near-term:

- Namespace-aware retrieval and path/package disambiguation.
- Multi-gold quality benchmark labels for duplicated symbol cases.
- Better Go and Ruby symbol extraction.
- Large-repo sharding by path/package/module.
- Tokenizer-aware payload packing when a provider tokenizer is available.
- Better VS Code status details for MCP config sources and graph health.
- Optional local embedding pipeline presets.

Longer-term:

- Agent-assisted graph audit and repair loops.
- Cross-agent shared repo memory protocol.
- More precise test-to-code and bug-to-fix edges.
- User-facing repo health report instead of raw benchmark scripts.

## Repository Split

This repository is the product/dev fork for coding-agent repo memory.

Use `KG-RAG-Research` for LongMemEval, cross-dialog memory experiments, and
paper benchmark work.

## License

MIT. See [LICENSE](LICENSE).
