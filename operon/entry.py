"""Console entry for the 1.0.0 root.

Every command is a catalog command: this module forwards the invocation to
:func:`operon.root_cli.main`, so the CLI, MCP and HTTP surfaces share one
command catalog.  The 4.x fallback and the workflow-module dispatch were
removed in C1.6; the catalog decides what exists, and anything else is refused
as ``unknown_command``.  ``operon mcp serve`` is a process entry, not a
catalog command, and is handled by ``root_cli`` before parsing.
"""

from __future__ import annotations

import sys


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    from .root_cli import main as root_main

    return root_main(argv, local_output=True)


if __name__ == "__main__":
    raise SystemExit(main())
