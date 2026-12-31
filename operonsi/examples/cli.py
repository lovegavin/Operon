"""Command line adapter for read-only example graphs."""
from __future__ import annotations

from .service import (
    ExampleError, get_example, list_examples, open_example,
    verify_example, verify_examples,
)


def run(args):
    action = getattr(args, "examples_action", None)
    if action == "list":
        return list_examples()
    if action in ("show", "get"):
        return get_example(args.id)
    if action == "open":
        return open_example(args.id)
    if action == "verify":
        if getattr(args, "verify_all", False) or not args.id:
            return verify_examples()
        return verify_example(args.id)
    raise ExampleError("unknown examples action", code="invalid_request")
