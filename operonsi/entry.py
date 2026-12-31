"""Product URL client and local installation lifecycle entry."""

from __future__ import annotations

import sys


def main(argv=None):
    if argv is None and sys.flags.isolated:
        from .studio_bootstrap import redirect
        status = redirect()
        if status is not None:
            return status
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not any(arg == "--url" or arg.startswith("--url=") for arg in arguments):
        from .root_cli import main as root_main, _split_globals, CLIError

        try:
            root, _, _, _, rest = _split_globals(arguments)
        except CLIError:
            rest = []
        local = tuple(rest[:2]) in {
            ("account", "bootstrap-token"), ("account", "bootstrap"), ("host", "serve"),
            ("host", "status"), ("host", "service"),
        } or rest in (["--version"], ["-V"], ["version"])
        if local:
            if tuple(rest[:2]) in {("host", "status"), ("host", "service")}:
                from . import host_service
                return host_service.main(root=root, argv=rest[1:] if rest[1] == "status" else rest[2:])
            return root_main(arguments)
    from .url_cli import main as client_main
    return client_main(arguments)


if __name__ == "__main__":
    raise SystemExit(main())
