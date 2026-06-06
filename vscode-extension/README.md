# Adaptive KG-RAG Beta VS Code Extension

This is a minimal beta wrapper around the installable Adaptive KG coding tool.
It does not crawl with an LLM. It calls the deterministic indexer, then shows
graph hits inside VS Code. It can either call the local Adaptive KG HTTP API or
fall back to the package CLI.

## Commands

- `Adaptive KG: Index Workspace`
- `Adaptive KG: Rebuild Workspace Graph`
- `Adaptive KG: Query Workspace Graph`
- `Adaptive KG: Configure Agent MCP`
- `Adaptive KG: Show Graph Status`
- `Adaptive KG: Open Graph Explorer`
- `Adaptive KG: Open Agent Protocol`
- `Adaptive KG: Review Pending Updates`
- `Adaptive KG: Start Local API Server`
- `Adaptive KG: Evaluate Local Model`

The MCP command opens an agent picker and writes or updates only the
`adaptive_kg` server entry for the selected target:

- Codex (user/global): `~/.codex/config.toml` (recommended for new Codex sessions)
- Claude Code: `.mcp.json`
- Cursor (user/global): `~/.cursor/mcp.json`
- Antigravity: `~/.gemini/antigravity/mcp_config.json`

MCP mode does not require model API keys from the user; Adaptive KG only exposes
repo-memory tools and the host agent keeps using its own session. The command
checks whether `adaptive_kg` already exists before writing, and prompts before
rewriting or adding another agent target.

The command also writes a managed repo-memory instruction block for the selected
agent (`AGENTS.md`, `CLAUDE.md`, `.cursor/rules/adaptive-kg-rag.mdc`, or
`GEMINI.md`). The instruction asks the agent to query the graph first, then read
only the missing source snippets identified by graph paths/symbols.

After writing config, restart the target agent or open a new session. MCP tools
are exposed by the agent runtime at startup; writing the file alone does not
hot-load `adaptive_kg_index`, `adaptive_kg_query`, or `adaptive_kg_status` into
an already-running session.

Use `Adaptive KG: Uninstall Agent MCP` to remove the managed MCP entry and the
managed instruction block from one target or all configured targets.

The graph explorer reads `.adaptive_kg/nodes.jsonl` and `edges.jsonl`, then lets
you search symbols/files, filter node and edge types, inspect related edges, and
open source locations from graph nodes.

Generated artifacts and result directories are intentionally excluded from the
main KG, but they are still discoverable through `.adaptive_kg/IGNORED_ARTIFACTS.md`.
Use that file when the user asks about eval outputs, generated reports, or build
products that should not pollute code-structure retrieval.

Use `Adaptive KG: Prepare LLM Graph Audit` to open a local audit packet for the
current graph. The command does not call a model API; the user or agent can
choose whether to send the packet to an LLM for manual graph review.

Use `Adaptive KG: Rebuild Workspace Graph` only when you intentionally want to
discard the old graph vectors and rebuild the repo with the current embedding
settings. Normal indexing stays incremental.

## Try it in Extension Development Host

1. Open `vscode-extension/` in VS Code.
2. Press `F5` and choose `Extension Development Host`.
3. In the new VS Code window, open the repository you want to index.
4. Optionally run `Adaptive KG: Start Local API Server`.
5. Run `Adaptive KG: Query Workspace Graph` from the Command Palette.

For source-tree development, the extension assumes the Python package is next
to this extension folder:

```text
KG-RAG-Research/
  src/
  vscode-extension/
```

Set `adaptiveKg.pythonPath` if your Python executable is not `python`.
The fallback CLI path runs:

```bash
python -m adaptive_kg.coding.cli index .
python -m adaptive_kg.coding.cli query . "..."
```

In a future packaged extension, these should become the installed
`adaptive-kg-code` command.

The API server listens on `adaptiveKg.apiHost` / `adaptiveKg.apiPort`
(`127.0.0.1:8765` by default). Index and query commands try the API first when
`adaptiveKg.useApiServer` is true, then fall back to direct CLI execution.

## Notes

- API indexing writes `.adaptive_kg/graph.pkl` into the target workspace.
- Indexing also writes `.adaptive_kg/` into the target workspace. That folder
  contains `nodes.jsonl`, `edges.jsonl`, `MANIFEST.md`, `AGENT_PROTOCOL.md`,
  and append-only `pending_updates.jsonl` for third-party coding agents.
- The local model evaluator expects Ollama-compatible HTTP at
  `http://localhost:11434`.
- Keep local models in answer/eval mode until they pass the quality gates in
  `docs/LOCAL_MODEL_NOTES.md`.
