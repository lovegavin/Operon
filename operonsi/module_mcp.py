"""Catalog-driven MCP entry for one core module.

The tool list itself lives in :mod:`operonsi.command_catalog` and the server in
:mod:`operonsi.mcp_server`; this module only keeps the legacy
``operonsi module-mcp --module NAME`` stdio entry and the helpers other adapters
and tests import.  It keeps no tool table of its own, which is precisely what
removed the old hand-written module tools.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Mapping

from . import mcp_server

USAGE = "usage: operonsi module-mcp --module NAME [--module-version V] [--root PATH]"


def tool_definitions(module: str | None = None, root: str | Path | None = None):
    """Return the catalog tools of one module (or every module)."""
    return mcp_server.tool_definitions(module=module)


def call_module_command(
    root: str | Path,
    token: str,
    module: str,
    command: str,
    arguments: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Call one module command with the same gates the unified server uses."""
    return mcp_server.dispatch_tool(root, token, f"{module}.{command}", arguments)


def serve(argv: list[str] | None = None) -> int:
    """Serve one module over stdio; the unified server does the real work."""
    parser = argparse.ArgumentParser(prog="operonsi module-mcp", add_help=False)
    parser.add_argument("--module")
    parser.add_argument("--module-version")
    parser.add_argument("--root")
    parser.add_argument("--mcp-token")
    parser.add_argument("-h", "--help", action="store_true")
    try:
        options = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit:
        sys.stderr.write(USAGE + "\n")
        return 2
    if options.help:
        sys.stdout.write(USAGE + "\n")
        return 0
    if not options.module:
        sys.stderr.write(USAGE + "\n")
        return 2
    passthrough = ["--module", options.module]
    if options.root:
        passthrough.extend(["--root", options.root])
    if options.mcp_token:
        passthrough.extend(["--mcp-token", options.mcp_token])
    return mcp_server.serve(passthrough)
