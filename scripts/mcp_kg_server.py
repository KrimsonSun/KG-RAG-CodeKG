"""Compatibility wrapper for the package MCP server."""

from __future__ import annotations

from adaptive_kg.coding.mcp import (
    AdaptiveKGMCPServer,
    main,
    read_mcp_messages,
    serve_stdio,
    write_mcp_message,
)

__all__ = [
    "AdaptiveKGMCPServer",
    "main",
    "read_mcp_messages",
    "serve_stdio",
    "write_mcp_message",
]


if __name__ == "__main__":
    raise SystemExit(main())
