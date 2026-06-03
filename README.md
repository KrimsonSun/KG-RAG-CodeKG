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

Direct model calls are a fallback for non-MCP workflows such as local
evaluation, HTTP-provider integrations, or standalone scripts. Those paths need
the user's own provider key. Current provider support:

- `openai`: `OPENAI_API_KEY`
- `anthropic` / `claude`: `ANTHROPIC_API_KEY`
- `gemini`: `GEMINI_API_KEY`
- `openrouter`: `OPENROUTER_API_KEY`
- `custom`: `KG_RAG_API_KEY` plus `KG_RAG_BASE_URL` for an OpenAI-compatible API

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
