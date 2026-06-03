# KG-RAG-CodeKG

Repo-local knowledge graph memory for coding agents.

This repository is the product/dev fork for the **repo memory** direction from
`KG-RAG-Research`. The original repository should keep moving on LongMemEval and
research benchmarks; this repository should focus on making repository memory
useful to Codex, Claude Code, Cursor, VS Code, and other coding tools.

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

For Codex MCP, copy [docs/CODEX_MCP_CONFIG.toml.example](docs/CODEX_MCP_CONFIG.toml.example)
into `.codex/config.toml` for the target repo, or use the VS Code command
`Adaptive KG: Enable Codex MCP For Workspace`.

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

## MCP Vs API Keys

Default product path: use MCP. When Codex, Claude Code, Cursor, or another agent
can call the Adaptive KG MCP server, this repo only supplies repo-memory tools.
The agent keeps using the user's existing subscription/session, so Adaptive KG
does not need the user to provide an API key.

The MCP server is not Codex-specific: `adaptive-kg-mcp --root .` is a generic
stdio MCP process. The VS Code beta currently has a one-click command for Codex
workspace config, but other MCP-capable coding tools can point at the same
command when they support stdio MCP.

中文说明：默认路线是 MCP，而不是让 Adaptive KG 自己保存用户的模型
API key。Codex、Claude Code、Cursor 或其他支持 stdio MCP 的 coding agent
可以继续使用它们自己的登录态、订阅或模型配置；Adaptive KG 只提供本地 repo
memory 工具。现在 VS Code beta 里的一键配置主要面向 Codex，但
`adaptive-kg-mcp --root .` 本身不是 Codex 专属协议。

Direct model calls are a fallback for non-MCP workflows such as local
evaluation, HTTP-provider integrations, or standalone scripts. Those paths need
the user's own provider key. Current provider support:

- `openai`: `OPENAI_API_KEY`
- `anthropic` / `claude`: `ANTHROPIC_API_KEY`
- `gemini`: `GEMINI_API_KEY`
- `openrouter`: `OPENROUTER_API_KEY`
- `custom`: `KG_RAG_API_KEY` plus `KG_RAG_BASE_URL` for an OpenAI-compatible API

## Algorithmic Ideas

Adaptive KG is not meant to be another file tree. The core idea is to keep a
typed, inspectable repo memory that a coding agent can query as a compact graph
slice instead of re-reading the whole repository or dumping a giant repo-map into
context.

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

- **Typed code graph instead of flat chunks.** The indexer extracts files,
  symbols, modules, imports, calls, tests, docs, and agent memory entities into
  graph nodes and edges. Queries return source locations and nearby graph
  structure, so the agent sees "what depends on what" instead of only text
  snippets that happen to match the query.

- **Hybrid retrieval.** Search combines deterministic code-token matching,
  lexical inverted-index candidates, lightweight embedding similarity, and graph
  expansion. The embedding score helps find semantically nearby nodes, while the
  lexical/index path keeps local queries fast and predictable without requiring
  a remote model call.

- **Context-budgeted graph packing.** Query responses are packed against an
  approximate token budget, with node/edge limits as secondary guardrails. The
  VS Code status view and API status expose graph storage, agent-export token
  estimates, and share of a 100M-token context window. The intended workflow is
  targeted graph slices, not full-graph dumps.

- **Agent-verifiable memory updates.** Generated graph exports are treated as
  machine state, while agent-proposed facts go through a pending-update protocol
  that can be reviewed before becoming durable memory. This keeps the memory
  useful for future agents without making hallucinated facts silently permanent.

What this is **not** yet: it is not a learned graph database, and the current
default encoder is a deterministic hashing encoder for local/offline behavior.
The adaptive embedding mechanism is implemented at the node-memory update layer;
future work can swap in stronger provider or local embeddings without changing
the graph/update protocol.

### 中文说明：算法创新点

Adaptive KG 不是想替代 IDE 里的文件树。文件树告诉用户“文件在哪里”，而
Adaptive KG 更关心“模型理解到的 repo 结构是什么、哪些节点和关系会被放进
上下文、这些 memory 大概要占多少 token”。它的目标是让 coding agent 查询一个
紧凑的图切片，而不是每次重新读完整仓库，或者把一个巨大的 repo-map 全部塞进
上下文窗口。

主要算法思路包括：

- **Adaptive node embedding memory（自适应节点 embedding 记忆）。** 每个图节点
  都保存一个 `NodeMemory`，里面有当前 embedding、观察次数、方差 EMA 和最近一次
  salience 信号。当同一个文件、symbol、module、test、decision 或 invariant 再次
  被观察到时，系统不会直接用新向量覆盖旧向量，而是用 Adaptive EMA 更新：

  ```text
  alpha_eff = base_alpha(n_obs)
              * surprise_factor(diff_sq, var_ema, n_obs)
              * emotion_boost(salience)
              * confidence_factor(confidence)
  ```

  直观上，早期记忆更新更快；已经稳定的节点不会被一次噪声观察轻易带偏；如果新观察
  和历史分布差异很大，系统又可以提高更新幅度，让 memory 对真实代码变化重新敏感。
  所以这里说的 adaptive embedding，准确地讲是“节点 embedding 的在线自适应记忆
  更新机制”，不是声称当前已经训练了一个专有的大模型 embedding。

- **Typed code graph（类型化代码图）而不是 flat chunks。** 索引器会把 file、
  symbol、module、import、call、test、doc 和 agent memory entity 抽成节点和边。
  查询返回的不只是文本片段，还包括 source location 和邻近图结构，让模型看到
  “谁定义了谁、谁依赖谁、哪个测试覆盖哪个实现”。

- **Hybrid retrieval（混合检索）。** 检索同时使用 deterministic code-token matching、
  lexical inverted index、轻量 embedding similarity 和 graph expansion。这样既能保留
  语义相似性，也能在本地保持可预测的速度和隐私，不需要默认调用远程模型。

- **Context-budgeted graph packing（按上下文预算打包图切片）。** Query 返回结果会按
  近似 token budget 打包，node/edge 数量只是第二层 guardrail。VS Code status 和 API
  status 会显示图存储大小、agent export 的 token 估算，以及相对于 100M-token context
  window 的占比。产品目标不是 dump 整张图，而是按任务拿刚好够用的子图。

- **Agent-verifiable memory updates（可审核的 agent 记忆更新）。** 生成的 graph export
  被当作机器状态；agent 提出的新事实会进入 pending-update protocol，之后可以审核再
  写入 durable memory，避免 hallucinated fact 悄悄变成长期记忆。

当前还没有完成的部分也要讲清楚：它现在不是 learned graph database；默认 encoder 是
为了本地/offline 可用而做的 deterministic hashing encoder。adaptive embedding 目前
发生在 node-memory update 层，未来可以替换成 OpenAI、Claude、Gemini、本地模型或自定义
embedding provider，而不需要重写图结构和更新协议。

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
- VS Code beta can index/query, enable Codex MCP, show status, browse the graph, open agent protocol, and review pending updates.

Useful graph entities include `File`, `Symbol`, `Module`, `Test`, `Bug`,
`Decision`, `Invariant`, `Commit`, and review findings. Useful edges include
`defines`, `tests`, `fixes`, `depends_on`, `constrains`, `covers`, and
`related_to`.

## Repository Split

Use this repo for the code-repository memory product line.

Use `KG-RAG-Research` for LongMemEval, memory research experiments, and paper
benchmark work.
