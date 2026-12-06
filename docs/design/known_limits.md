# Known limits

## Streaming inputs into isolated-environment steps

Every operator that declares `resources.environment` is executed through
`operon.environments.proxy_step` (see `src/task/step/__init__.py`). The generated
`EnvironmentStep` sets `supports_streaming = False`, so the runner fully
materialises the input before the step runs. A disk-form source that streams
within a small budget is therefore densified on the way into the step and can
exceed the configured memory budget (`MemoryBudgetError`).

The source preparation itself streams (verified by
`tests/test_audit_fixes.py::test_mtx_preparation_streams_without_full_densification`),
and the failing half is marked `xfail(strict=True)` with that reason. Fixing it
means teaching the isolated-environment protocol to pass disk artifacts by path
and letting `EnvironmentStep` advertise streaming support; until then, operators
that need streaming must run in the host interpreter.

Tracked as: `docs/coverage/E2E-2026-12-04.md` blocker list, item "proxy streaming".
