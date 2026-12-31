"""OperonSI 1.0.0 HTTP API (v0).

One authenticated surface for the 1.0.0 Studio UI. Every mutating call goes
through the same command implementation the CLI uses; this package only
translates HTTP into the command catalog and back.

The old ``src.web`` package (4.x/6.0.0 Studio) is legacy and untouched.
"""

from src.web.v0.app import create_app

__all__ = ["create_app"]
