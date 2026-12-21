"""Start the Operon 1.0.0 v0 HTTP API for the Studio UI.

    python -m scripts.host_http --root <root> --port 0

The process prints one line ``OPERON_READY {"url": "...", ...}`` on stdout as
soon as the socket is bound so a desktop shell can attach. ``--port 0`` picks a
free loopback port; the URL is what the shell (and a browser) should use.
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def free_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="operon-host-http", description=__doc__)
    parser.add_argument("--root", default=None, help="root directory (default: OPERON_ROOT or CWD)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--releases", default=None, help="directory served by /downloads (trial packages)")
    args = parser.parse_args(argv)
    import os

    if args.releases:
        os.environ["OPERON_RELEASES_DIR"] = str(Path(args.releases).expanduser().resolve())

    from src.web.v0 import create_app

    root = Path(args.root).expanduser().resolve() if args.root else None
    app = create_app(root)
    root_path = app.state.root
    port = args.port or free_port(args.host)
    url = f"http://{args.host}:{port}"
    print(
        "OPERON_READY "
        + json.dumps({"url": url, "root": str(root_path), "pid": __import__("os").getpid()}),
        flush=True,
    )
    try:
        import uvicorn
    except ImportError as error:  # pragma: no cover - environment issue
        print(f"uvicorn is required: {error}", file=sys.stderr)
        return 2
    uvicorn.run(app, host=args.host, port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
