# Adaptive KG API And Integrations

Adaptive KG is intended to be a persistent, shareable repo-memory service for
coding agents. The IDE extension is the human-facing entry point; the local API
is the stable integration point for Continue, Serena-style tools, MCP servers,
Claude Code, Codex, Cursor Agent, and other agents.

## Local API

Start the stdlib-only local server:

```bash
adaptive-kg-code serve --host 127.0.0.1 --port 8765
```

Default graph location for a workspace:

```text
<workspace>/.adaptive_kg/graph.pkl
<workspace>/.adaptive_kg/nodes.jsonl
<workspace>/.adaptive_kg/edges.jsonl
<workspace>/.adaptive_kg/pending_updates.jsonl
```

### `POST /v1/index`

Incrementally index a workspace and refresh the agent-readable export.

```json
{
  "root": "/path/to/repo",
  "incremental": true,
  "agent_export": true
}
```

### `POST /v1/query`

Retrieve graph hits and an expanded subgraph.

```json
{
  "root": "/path/to/repo",
  "query": "where are markdown links resolved",
  "top_k": 8,
  "hops": 1,
  "ensure_indexed": true
}
```

### `POST /v1/delete_path`

Remove a deleted or intentionally excluded file from the persistent graph.

```json
{
  "root": "/path/to/repo",
  "path": "packages/docs/src/oldFile.ts"
}
```

### `POST /v1/propose_update`

Append an agent proposal to `pending_updates.jsonl`. Generated graph files stay
read-only; validators can later accept, reject, or rewrite proposals.

```json
{
  "root": "/path/to/repo",
  "update": {
    "op": "upsert_edge",
    "src_external_id": "symbol:a.py:A",
    "dst_external_id": "symbol:b.py:B",
    "type": "CALLS",
    "evidence": "a.py:42",
    "confidence": 0.8
  }
}
```

### `POST /v1/summary`

Return node/edge counts and node type distribution for dashboards.

### `POST /v1/pending_updates`

Read queued agent proposals without mutating graph state.

```json
{
  "root": "/path/to/repo",
  "limit": 50
}
```

### `POST /v1/status`

Return graph existence, export manifest state, pending-update count, and the
summary payload in one response.

```json
{
  "root": "/path/to/repo"
}
```

## Continue Provider Direction

Continue has built-in context providers such as file, code, codebase, and
repo-map, and its docs describe MCP support as a context-provider route. The
recommended integration path is therefore:

1. Keep this local HTTP API as the canonical repo-memory service.
2. Add a thin Continue context provider or MCP adapter that calls `/v1/query`.
3. Render returned hits as context items using full repository paths from the
   API payload.
4. Use `/v1/propose_update` for agent-discovered graph changes, rather than
   editing `nodes.jsonl` or `edges.jsonl` directly.

This keeps the graph persistent and shareable across IDEs and agents instead of
locking the memory layer inside one editor plugin.

## VS Code Beta

The VS Code extension can now start the local API server:

```text
Adaptive KG: Start Local API Server
```

Index/query commands try the local API first and fall back to the CLI if the
server is not running. This gives a simple user-facing workflow while keeping
the provider architecture open.

## MCP / Serena-Style Direction

Serena-style semantic coding tools are a good adapter target, not the center of
the product. The core service should expose stable operations:

- `kg.index`
- `kg.query`
- `kg.neighbors`
- `kg.delete_path`
- `kg.propose_update`
- `kg.summary`
- `kg.status`
- `kg.pending_updates`

An MCP adapter can wrap these operations without changing graph storage,
retrieval, or validation logic.

## Codex MCP MVP

Codex supports MCP servers in both the CLI and IDE extension, with config shared
through `config.toml`. This repo includes a minimal stdio MCP server:

```bash
adaptive-kg-mcp --root .
```

For source-tree development without installing console scripts, the equivalent
is:

```bash
PYTHONPATH=src python -m adaptive_kg.coding.cli mcp --root .
```

The repo-scoped example config is:

```text
docs/CODEX_MCP_CONFIG.toml.example
```

Enable it locally:

```bash
mkdir -p .codex
cp docs/CODEX_MCP_CONFIG.toml.example .codex/config.toml
```

Then restart Codex or the Codex IDE extension. The MCP server exposes:

- `adaptive_kg_index`
- `adaptive_kg_query`
- `adaptive_kg_delete_path`
- `adaptive_kg_propose_update`
- `adaptive_kg_summary`
- `adaptive_kg_status`
- `adaptive_kg_pending_updates`

This is the lowest-friction MVP for Codex users: the model keeps using the
user's existing Codex subscription/session, while Adaptive KG only supplies
repo-memory tools and persistent graph context. It avoids browser-cookie hacks,
shared accounts, and unofficial ChatGPT/Claude web automation.

## Direct API Provider Fallback

MCP-capable hosts should not need Adaptive KG to collect model API keys. The
repo-memory tool process only indexes, queries, summarizes, deletes stale graph
facts, and records proposed updates.

When there is no MCP host, direct model calls can use user-supplied provider
credentials from `.env`:

```bash
PYTHONPATH=src python -m scripts.evaluate_local_llm . --provider openai --model gpt-4o-mini
PYTHONPATH=src python -m scripts.evaluate_local_llm . --provider anthropic --model claude-sonnet-4-20250514
PYTHONPATH=src python -m scripts.evaluate_local_llm . --provider gemini --model gemini-2.0-flash
PYTHONPATH=src python -m scripts.evaluate_local_llm . --provider openrouter --model qwen/qwen3-coder
PYTHONPATH=src python -m scripts.evaluate_local_llm . --provider custom --model my-model --base-url https://api.example.com/v1
```

Provider env vars:

- `OPENAI_API_KEY`
- `ANTHROPIC_API_KEY`
- `GEMINI_API_KEY`
- `OPENROUTER_API_KEY`
- `KG_RAG_API_KEY` and `KG_RAG_BASE_URL` for custom OpenAI-compatible APIs
