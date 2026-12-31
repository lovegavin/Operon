"""Read-only example graphs for the studio.

Opening an example is a pure read: it returns a whole graph, its parameters and
the derived example-level asset plan so a client can create an ordinary
editable workflow.  Nothing here writes user files or touches the network.
"""
from __future__ import annotations

from fastapi import HTTPException
from pydantic import BaseModel

from operonsi.examples.service import (
    ExampleError, get_example, list_examples, open_example,
    verify_example, verify_examples,
)


class VerifyRequest(BaseModel):
    id: str | None = None


def _fail(exc: ExampleError):
    status = 404 if exc.code in ("example_not_found", "example_missing") else 400
    raise HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})


def mount_examples(app, service):
    @app.get("/api/examples")
    def examples():
        try:
            return list_examples()
        except ExampleError as exc:
            _fail(exc)

    @app.get("/api/examples/{example_id}")
    def example(example_id: str):
        try:
            return get_example(example_id)
        except ExampleError as exc:
            _fail(exc)

    @app.post("/api/examples/{example_id}/open")
    def open_(example_id: str):
        try:
            return open_example(example_id)
        except ExampleError as exc:
            _fail(exc)

    @app.post("/api/examples/verify")
    def verify(request: VerifyRequest | None = None):
        try:
            if request and request.id:
                return verify_example(request.id)
            return verify_examples()
        except ExampleError as exc:
            _fail(exc)
