# Coding-Agent RAG Plugin Track

This track turns the KG memory scaffold into a repo-memory layer for coding
agents. It is useful product work, but it is not the main cross-dialog memory
claim by itself.

## What It Does

The coding track indexes a repository into a persistent graph containing files,
symbols, imports, calls, type references, and selected role evidence. Agents can
then retrieve compact context or propose graph updates.

Current surfaces:

- CLI export: `scripts/code_graph_demo.py`
- stdio MCP: `scripts/mcp_kg_server.py`
- optional HTTP API: `scripts/serve_kg_api.py`
- beta VS Code wrapper: `vscode-extension/`
- agent-readable files: `.adaptive_kg/nodes.jsonl`, `edges.jsonl`,
  `AGENT_PROTOCOL.md`, `pending_updates.jsonl`

## Default User Experience

Default should be **on-demand MCP stdio**, not Docker and not an always-on
server. MCP is also the default way to avoid asking the user for model API
keys: Adaptive KG exposes repo-memory tools, while the host agent keeps using
the user's existing Codex, Claude Code, Cursor, or IDE session.

Target flow:

1. User installs the VS Code/Codex plugin or package.
2. User enables Adaptive KG for a workspace.
3. The plugin writes project-scoped MCP config.
4. Codex/Claude/Cursor launches the MCP process only when the agent session
   starts.
5. The graph persists in `.adaptive_kg/`.
6. User checks graph health through `adaptive-kg-code status .` or the VS Code
   status command.

The user should not need to keep a Docker container running for a single local
workspace, and should not need to enter an API key just to use MCP-backed repo
memory.

## API Provider Fallback

Direct model calls are a fallback for cases where there is no MCP-capable host
agent or where a standalone script needs to evaluate model behavior. In that
mode, the user supplies their own provider key through `.env` or an explicit
CLI option.

Supported direct-call providers:

- `openai`: OpenAI Chat Completions with `OPENAI_API_KEY`
- `anthropic` / `claude`: Anthropic Messages API with `ANTHROPIC_API_KEY`
- `gemini`: Gemini `generateContent` with `GEMINI_API_KEY`
- `openrouter`: OpenRouter OpenAI-compatible chat completions with `OPENROUTER_API_KEY`
- `custom`: OpenAI-compatible chat completions with `KG_RAG_API_KEY` and `KG_RAG_BASE_URL`

## When To Use HTTP Or Docker

Use the local HTTP API when:

- a VS Code extension and multiple agents need to share one service
- Continue or another provider expects HTTP context providers
- a dashboard watches graph status

Use Docker only when:

- a team wants a shared service
- indexing runs remotely
- CI or scheduled benchmark jobs need reproducibility

## What Makes It Different

The coding plugin is not trying to beat every mature code search/indexer on
parser coverage yet. Its intended differentiation is:

- persistent, shareable graph memory across agents
- explicit stale fact deletion and incremental updates
- agent writeback through proposals instead of direct mutation
- graph-structured context packing under tight budgets
- benchmark accounting that reports model, context, architecture, and cost

## Current Evidence

This fork should treat old benchmark results as historical guidance, not as the
main product claim. Detailed paper/evaluation artifacts belong in
`KG-RAG-Research`; this repository should keep only lightweight tests and local
smoke checks that help the repo-memory product move quickly.

- Synthetic/adversarial code fixtures are useful for regression testing.
- Real-repo indexing checks are useful for validating scale and context budget.
- Research benchmark reports should be summarized in docs only when they change
  product requirements.

## Near-Term Product Tasks

1. Let the VS Code beta write or update project-scoped MCP config.
2. Add a graph status panel: indexed files, stale/deleted paths, last update.
3. Add a small Continue provider or MCP route.
4. Keep benchmark scripts out of the user-facing plugin path.

## Installable Commands

The coding tool now has package entry points:

```bash
adaptive-kg-code index .
adaptive-kg-code query . "where is graph retrieval implemented"
adaptive-kg-code summary .
adaptive-kg-code status .
adaptive-kg-code pending-updates .
adaptive-kg-code delete-path . old/file.py
adaptive-kg-code serve --host 127.0.0.1 --port 8765
adaptive-kg-mcp --root .
```

The old `scripts/` commands remain compatibility wrappers. New plugin work
should call the installable commands or `adaptive_kg.coding` package modules.

## Non-Goals For The Default Plugin

- No browser-cookie automation for Claude/GPT subscriptions.
- No mandatory local LLM.
- No always-on Docker requirement.
- No direct agent writes into `nodes.jsonl` or `edges.jsonl`.
