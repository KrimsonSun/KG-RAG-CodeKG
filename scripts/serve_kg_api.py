"""Compatibility wrapper for the coding-tool CLI HTTP server."""

from __future__ import annotations

import sys

from adaptive_kg.coding.cli import main


if __name__ == "__main__":
    raise SystemExit(main(["serve", *sys.argv[1:]]))
