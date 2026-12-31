"""Module entry point: ``python -m operonsi.examples <action>``."""
from __future__ import annotations

import argparse
import json

from .build import main as build_main
from .service import get_example, list_examples, open_example, verify_example, verify_examples


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m operonsi.examples")
    actions = parser.add_subparsers(dest="action", required=True)

    build = actions.add_parser("build", help="Expand template routes into whole graphs")
    build.add_argument("--output")
    build.add_argument("--json", action="store_true", dest="as_json")
    build.add_argument("--force", action="store_true")
    build.add_argument("--all", action="store_true", help="build every route (default)")

    actions.add_parser("list", help="List stored examples")
    show = actions.add_parser("show", help="Show one stored example")
    show.add_argument("id")
    opened = actions.add_parser("open", help="Return the graph an example opens into")
    opened.add_argument("id")
    verify = actions.add_parser("verify", help="Verify stored examples")
    verify.add_argument("id", nargs="?")
    verify.add_argument("--all", action="store_true", dest="verify_all")

    args = parser.parse_args(argv)
    if args.action == "build":
        forwarded = []
        if args.output:
            forwarded.extend(["--output", args.output])
        if args.as_json:
            forwarded.append("--json")
        if args.force:
            forwarded.append("--force")
        return build_main(forwarded)
    if args.action == "list":
        result = list_examples()
    elif args.action == "show":
        result = get_example(args.id)
    elif args.action == "open":
        result = open_example(args.id)
    else:
        result = verify_examples() if args.verify_all or not args.id else verify_example(args.id)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
