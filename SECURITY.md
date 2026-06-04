# Security And Privacy

Adaptive KG is local-first repo memory for coding agents.

- Repository indexing runs locally by default.
- Generated graph state is written under `.adaptive_kg/` in the target repo.
- `.env`, `.adaptive_kg/`, `cache/`, and benchmark outputs should not be committed.
- MCP mode does not require Adaptive KG to collect model API keys; the host agent keeps using its own session.
- External LLM or embedding API calls are opt-in through local environment variables.
- API keys are read from local environment variables or `.env`; they are not stored in graph exports.

If you report a security issue, please avoid including secrets, private source
code, or full graph exports. Open a private report if the hosting platform
supports it, or contact the maintainer directly.
