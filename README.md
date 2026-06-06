# KG-RAG-CodeKG

Public beta: local-first knowledge graph repo memory for coding agents.

This repository is the product/dev fork for the **repo memory** direction from
`KG-RAG-Research`. The original repository should keep moving on LongMemEval and
research benchmarks; this repository should focus on making repository memory
useful to Codex, Claude Code, Cursor, VS Code, and other coding tools.

Default mode is Hash/KG: offline, low-latency, and no API key required. Real
embedding backends are optional quality mode for fuzzy semantic retrieval. MCP
is the preferred integration path because the host agent keeps using its own
model session.

See [SECURITY.md](SECURITY.md) for privacy notes and
[KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) for beta limitations.

## Scope

This fork keeps the parts needed for a local coding-agent memory layer:

- Python package: `adaptive_kg`
- Code graph indexing and query helpers
- Agent-readable exports under `.adaptive_kg/`
- CLI entry point: `adaptive-kg-code`
- MCP entry point: `adaptive-kg-mcp`
- Optional local HTTP API
- VS Code beta wrapper

It intentionally leaves out generated benchmark caches, LongMemEval worktrees,
and Multi-SWE/LongMemEval result artifacts.

## Quick Start

```bash
pip install -e .[dev]
pytest tests/ -q
adaptive-kg-code index .
adaptive-kg-code query . "where is graph retrieval implemented"
adaptive-kg-code status .
```

Run the MCP server for a local workspace:

```bash
adaptive-kg-mcp --root .
```

Try the repo-memory loop:

```bash
adaptive-kg-code index .
adaptive-kg-code query . "where is MCP implemented"
adaptive-kg-code status .
adaptive-kg-code pending-updates .
```

For MCP setup, use the VS Code command `Adaptive KG: Configure Agent MCP` or
copy [docs/CODEX_MCP_CONFIG.toml.example](docs/CODEX_MCP_CONFIG.toml.example)
into `.codex/config.toml` for Codex.

Run the optional local HTTP API:

```bash
adaptive-kg-code serve --host 127.0.0.1 --port 8765
```

## Local Secrets

API keys and provider settings are local-only. Keep them in `.env`; this file is
ignored by git.

```bash
cp /path/to/old/KG-RAG-Research/.env .env
git check-ignore .env
```

Do not commit `.env`, generated `.adaptive_kg/` state, `cache/`, or benchmark
outputs.

## MCP, Agents, And API Keys / MCP、Agent 和 API key

Adaptive KG's default product path is MCP, not "bring us your model key." When a
host agent such as Codex, Claude Code, Cursor, or Antigravity can launch the
Adaptive KG MCP server, Adaptive KG only provides local repo-memory tools. The
agent keeps using its own account, subscription, model routing, and permission
flow.

默认体验应该是：用户已经在 Codex、Claude Code、Cursor、Antigravity 等工具里登录
或配置好了模型，Adaptive KG 不再重复索要 API key。它只把当前仓库的知识图谱作为
MCP 工具暴露出去，让这些 Agent 在需要 repo context 时来查询。

`adaptive-kg-mcp --root .` is a generic stdio MCP process. The VS Code extension
can write MCP config for multiple agents from one dropdown:

- Codex user/global config: `~/.codex/config.toml`
- Claude Code project config: `.mcp.json`
- Cursor user/global config: `~/.cursor/mcp.json`
- Antigravity user config: `~/.gemini/antigravity/mcp_config.json`

也就是说，一键配置不是 Codex 专属能力；Codex 只是第一个接入目标。现在的设计是从
VS Code 里选择 Agent，然后把同一个 Adaptive KG MCP server 写进对应工具的 MCP
配置文件。

The extension also writes a small agent instruction block for the selected
target: `AGENTS.md` for Codex, `CLAUDE.md` for Claude Code, a Cursor rule under
`.cursor/rules/`, or `GEMINI.md` for Antigravity/Gemini-style agents. The
instruction tells the agent to prefer `adaptive_kg_status` / `adaptive_kg_query`
for repo understanding and only read direct source snippets when graph evidence
is missing or needs verification.

After writing config, restart the agent or open a new session so the runtime can
expose `adaptive_kg_*` tools. Use `Adaptive KG: Uninstall Agent MCP` to remove
the managed MCP entry and the managed instruction block from one target or all
configured targets.

对用户来说可以这么理解：项目级配置通常是“每个仓库配置一次”，这样 Agent 查询的就是
当前仓库的 `.adaptive_kg/`；用户级配置更像“这台机器配置一次”。VS Code 插件会在写入前
检查 `adaptive_kg` 是否已经存在：已经配置过的 Agent 不会重复追加；如果当前仓库已经
接入了另一个 Agent，再选择新的 Agent 时会提示用户确认。

Direct model calls remain a fallback for non-MCP workflows such as local
evaluation, HTTP-provider integrations, or standalone scripts. Those paths need
the user's own API key and are separate from a Codex/Claude/Cursor subscription.
Current generation-provider support:

- `openai`: `OPENAI_API_KEY`
- `anthropic` / `claude`: `ANTHROPIC_API_KEY`
- `gemini`: `GEMINI_API_KEY`
- `openrouter`: `OPENROUTER_API_KEY`
- `custom`: `KG_RAG_API_KEY` plus `KG_RAG_BASE_URL` for an OpenAI-compatible API

## Algorithmic Ideas / 算法思路

Adaptive KG is not meant to be another file tree. The core idea is to keep a
typed, inspectable repo memory that a coding agent can query as a compact graph
slice instead of re-reading the whole repository or dumping a giant repo-map into
context.

Adaptive KG 不是想替代 IDE 的文件树。文件树告诉用户“文件在哪里”；Adaptive KG
更关心“模型重建出来的 repo 结构是什么、哪些节点和关系会进入上下文、这份 memory
大概要占多少 token”。它服务的是 coding agent 的上下文选择，而不是人工点文件。

The main algorithmic pieces are:

- **Adaptive node embedding memory.** Every graph node stores a `NodeMemory`
  embedding plus update statistics: observation count, variance EMA, and the
  last salience signal. When the same file, symbol, module, test, decision, or
  invariant is observed again, the writer does not blindly replace the old
  vector. It applies an Adaptive EMA update:

  ```text
  alpha_eff = base_alpha(n_obs)
              * surprise_factor(diff_sq, var_ema, n_obs)
              * emotion_boost(salience)
              * confidence_factor(confidence)
  ```

  Early observations move quickly, stable nodes become harder to perturb, noisy
  observations are damped, and genuine distribution shifts can wake the memory
  back up. This is the "adaptive embedding" part of the project today: online
  embedding memory for each repo-KG node, inspired by fast-wakeup/damped-update
  memory systems and Kalman-style variance-aware fusion.

- **自适应节点 embedding 记忆。** 每个图节点都有自己的 `NodeMemory`。当同一个
  file、symbol、module、test、decision 或 invariant 被再次观察到时，系统不会直接
  覆盖旧向量，而是用 Adaptive EMA 把新观察融合进去。早期记忆更新更快；稳定节点不
  容易被一次噪声带偏；真实代码变化出现时，surprise factor 又可以提高更新幅度，让
  memory 重新跟上仓库变化。

- **Typed code graph instead of flat chunks.** The indexer extracts files,
  symbols, modules, imports, calls, tests, docs, and agent memory entities into
  graph nodes and edges. Queries return source locations and nearby graph
  structure, so the agent sees "what depends on what" instead of only text
  snippets that happen to match the query.

- **类型化代码图，而不是平铺 chunk。** 索引器会把 file、symbol、module、import、
  call、test、doc 和 agent memory entity 抽成节点和边。查询返回的不只是文本片段，
  还包括 source location 和邻近图结构，让模型看到“谁定义了谁、谁依赖谁、哪个测试
  覆盖哪个实现”。

- **Hybrid retrieval.** Search combines deterministic code-token matching,
  lexical inverted-index candidates, lightweight embedding similarity, and graph
  expansion. The embedding score helps find semantically nearby nodes, while the
  lexical/index path keeps local queries fast and predictable without requiring
  a remote model call.

- **混合检索。** 检索同时使用 deterministic code-token matching、lexical
  inverted index、轻量 embedding similarity 和 graph expansion。这样既保留语义相似
  性，也能保持本地速度和隐私；默认不需要远程模型调用。

- **Context-budgeted graph packing.** Query responses are packed against an
  approximate token budget, with node/edge limits as secondary guardrails. The
  VS Code status view and API status expose graph storage, agent-export token
  estimates, and share of a 100M-token context window. The intended workflow is
  targeted graph slices, not full-graph dumps.

- **按上下文预算打包图切片。** Query 返回结果会按近似 token budget 打包，node/edge
  数量只是第二层 guardrail。VS Code status 和 API status 会显示图存储大小、agent
  export 的 token 估算，以及相对于 100M-token context window 的占比。目标不是 dump
  整张图，而是按任务拿刚好够用的子图。

- **Agent-verifiable memory updates.** Generated graph exports are treated as
  machine state, while agent-proposed facts go through a pending-update protocol
  that can be reviewed before becoming durable memory. This keeps the memory
  useful for future agents without making hallucinated facts silently permanent.

- **可审核的 agent 记忆更新。** 生成的 graph export 被当作机器状态；agent 提出的
  新事实会进入 pending-update protocol，之后可以审核再写入 durable memory，避免
  hallucinated fact 悄悄变成长期记忆。

This does **not** require training a model to be useful. The default encoder is a
deterministic hashing encoder so indexing works locally and offline. A stronger
embedding backend is optional developer infrastructure: it can call a separate
embedding API or a local embedding model to create better vectors, then Adaptive
EMA decides how those vectors update over time. This is not the same thing as a
chat-agent subscription, and it is not required for MCP mode.

这件事不是必须先训练模型才能继续。默认 hashing encoder 是为了保证本地、离线、可测试。
更现实的下一步是把 embedding backend 做成可选项：需要更高语义质量时，开发者可以单独接
OpenAI embedding API、Gemini embedding API、本地 embedding 模型，或 OpenAI-compatible
自定义接口。这里的 embedding API 和 Codex/Claude/Cursor 的 LLM 订阅不是一回事；普通
MCP 用户不需要配置它。真正训练或 fine-tune embedding 模型可以作为后续研究方向，但不是
MVP 的前置条件。

Optional embedding backends are controlled by environment variables. If none of
these are set, Adaptive KG stays fully offline:

```bash
# Default: offline deterministic hashing
ADAPTIVE_KG_EMBEDDING_PROVIDER=hashing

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

如果切换 embedding backend，建议重新索引仓库，因为旧图里的向量维度和新 backend
可能不同。这个选择是有意保守的：默认不花钱；只有开发者明确打开 API-backed embedding
时才会调用外部 embedding API。

## Ignore Rules And Artifacts

Adaptive KG keeps generated files and result artifacts out of the main code
graph by default. This avoids polluting repo-memory retrieval with `.next/`,
`node_modules/`, build outputs, eval outputs, caches, and prior `.adaptive_kg/`
exports.

如果某个项目有自己的垃圾目录或实验产物目录，可以把
`.adaptive_kgignore.example` 复制成项目根目录的 `.adaptive_kgignore` 并增删规则。
这些路径不会进主图，但不会对 Agent 完全隐身：每次导出 graph 时会生成
`.adaptive_kg/IGNORED_ARTIFACTS.md`，告诉 LLM 哪些结果产物、报告、build artifacts
需要单独用文件搜索查看。

## Development Direction

The near-term goal is a repo-memory MVP that can:

- index files, symbols, imports, calls, tests, and docs into a persistent graph
- retrieve diff-aware context for coding-agent review
- remember decisions, invariants, prior bugs, and review lessons
- expose tools through MCP/CLI/IDE surfaces without requiring Docker
- keep default operation local and private on the user's machine

Current experience checklist:

- CLI can index, query, summarize, show status, delete stale paths, and show pending updates.
- MCP exposes index/query/delete/propose/summary/status/pending-update tools.
- VS Code beta can index/query, enable Codex MCP, show status, browse the graph, prepare an LLM graph audit packet, open agent protocol, and review pending updates.

Useful graph entities include `File`, `Symbol`, `Module`, `Test`, `Bug`,
`Decision`, `Invariant`, `Commit`, and review findings. Useful edges include
`defines`, `tests`, `fixes`, `depends_on`, `constrains`, `covers`, and
`related_to`.

## Repository Split

Use this repo for the code-repository memory product line.

Use `KG-RAG-Research` for LongMemEval, memory research experiments, and paper
benchmark work.
