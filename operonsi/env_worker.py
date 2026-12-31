"""Execute one step inside an isolated interpreter; invoked by operonsi.environments."""
from __future__ import annotations

import importlib
import json
import os
import sys
import traceback
from pathlib import Path

class _Memory:
    """Minimal stand-in for the host memory object inside the bridge."""

    def __init__(self, run_dir):
        self.run_dir = run_dir
        self.data_dir = run_dir
        self.cache_dir = run_dir


class Context:
    def __init__(self, params, directory=None, artifacts_root=None, out_dir=None, exports=None):
        self.step_params = params
        self.params = {}
        self.manifest = {}
        self.metadata = {}
        bridge_dir = Path(directory) if directory else None
        # The export registry belongs to the parent runner. A consuming step (export_results,
        # concat) resolves a producer's native files from its report under the task output
        # root, so both travel with the request instead of being recreated empty here.
        self.artifacts = {"exports": list(exports or [])}
        self.out_dir = Path(out_dir).expanduser() if out_dir else (bridge_dir or Path.cwd())
        # Steps use ``ctx.task_dir`` to look for the cancellation marker, exactly as they do
        # under the in-process worker where the task directory is the job directory.  Inside
        # the bridge the only directory that exists for the step is its run directory.
        self.task_dir = bridge_dir or self.out_dir
        self.memory = _Memory(self.out_dir)
        self.values = {}
        # The bridge directory disappears when the step returns, so files a step publishes for
        # later steps are rooted in the task that owns it.  The parent hands that directory
        # over; without it the run directory keeps the historical in-process behaviour.
        self.artifacts_root = Path(artifacts_root).expanduser() if artifacts_root else self.out_dir / "artifacts"

    def artifact_path(self, relative: str) -> Path:
        """Resolve a path under the artifact root, creating parents."""
        target = (self.artifacts_root / relative).expanduser()
        base = self.artifacts_root.expanduser().resolve()
        try:
            resolved = target.resolve()
        except OSError as exc:  # pragma: no cover - defensive
            raise ValueError(f"artifact path {relative!r} cannot be resolved: {exc}") from exc
        if resolved != base and base not in resolved.parents:
            raise ValueError(f"artifact path {relative!r} escapes the artifact directory {base}")
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def __setitem__(self, key, value):
        self.values[key] = value

    def __getitem__(self, key):
        return self.values[key]

    def event(self, *args, **kwargs):
        pass


_ENCODER_MODULES = (
    "operonsi_core.readers._encoder",
    "src.reader.readers._encoder",
    "src.core.encoding",
)


def _encoder_class():
    """Return the label-encoder class the running library actually ships.

    Reader packages import ``LabelEncoder`` from their own distribution
    (``operonsi_core.readers._encoder``), which is a different class object from
    the copies in ``src.reader.readers`` and ``src.core.encoding``.  Reviving a
    wire encoder with the wrong class makes ``isinstance`` checks in the steps
    fail and silently degrades labels to numbers, so prefer the library copy.
    """
    failures = []
    for module_name in _ENCODER_MODULES:
        try:
            module = __import__(module_name, fromlist=["LabelEncoder"])
        except Exception as exc:  # noqa: BLE001 - first import that works wins
            failures.append("%s: %s" % (module_name, exc))
            continue
        classifier = getattr(module, "LabelEncoder", None)
        if classifier is not None:
            return classifier
        failures.append("%s: no LabelEncoder" % module_name)
    raise ImportError("no LabelEncoder available (%s)" % "; ".join(failures))


def _revive(value):
    if isinstance(value, dict):
        if set(value) == {"__float__"}:
            return float(value['__float__'])
        if set(value) == {"__labelencoder__"}:
            encoder = _encoder_class()()
            encoder.mapping = {k: int(v) for k, v in value["__labelencoder__"].items()}
            encoder.inverse = {code: label for label, code in encoder.mapping.items()}
            return encoder
        return {k: _revive(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_revive(v) for v in value]
    return value


def _prepend_environment_path() -> None:
    """Expose the executing environment's executables to child processes."""
    executable = Path(sys.executable).resolve()
    directories = [executable.parent]
    scripts = executable.parent / "Scripts"
    if scripts.is_dir():
        directories.append(scripts)
    current = os.environ.get("PATH", "")
    parts = [str(item) for item in directories]
    if current:
        parts.append(current)
    os.environ["PATH"] = os.pathsep.join(parts)


def _register_readers(directory) -> None:
    """Restore the reader table the parent pipeline published for this step."""
    published = directory / "readers.json"
    if not published.is_file():
        return
    from operonsi.plugins import register_readers
    register_readers(json.loads(published.read_text(encoding="utf-8")))


def _apply_resource_environment():
    """Export declared resource roots before the step module is imported."""

    try:
        from src.task.step.steps import _resources_common

        _resources_common.apply_environment()
    except Exception:
        # Older libraries do not carry the helper; the step still resolves its
        # parameters exactly as before.
        return


def main():
    _prepend_environment_path()
    _apply_resource_environment()
    directory = Path(sys.argv[1])
    request = json.loads((directory / "request.json").read_text(encoding="utf-8"))
    try:
        _register_readers(directory)
        from src.core.forms import Form
        module, name = request["entry_point"].split(":", 1)
        cls = getattr(importlib.import_module(module), name)
        inputs = []
        from src.core.files import FileArtifact
        for index, meta in enumerate(request["inputs"]):
            if meta.get("kind") == "file":
                inputs.append(FileArtifact(
                    format=meta["format"],
                    files={str(key): str(value) for key, value in meta["files"].items()},
                    info=_revive(meta.get("info", {})),
                    fingerprints={str(key): dict(value)
                                  for key, value in (meta.get("fingerprints") or {}).items()}))
                continue
            import numpy as np
            data = np.load(directory / f"input{index}.npy", allow_pickle=False, mmap_mode='c')
            inputs.append(Form(data=data, dims=meta["dims"], labels=meta["labels"],
                               info=_revive(meta.get("info", {})), axis_info=meta.get("axis_info", {})))
        ctx = Context(request["params"], directory, request.get("artifacts_root"),
                     out_dir=request.get("out_dir"), exports=request.get("exports"))
        step = cls()
        step.run(ctx, inputs)
        export = step.export(ctx) or {}
        output_name = request.get("output_name") or request["params"].get("output")
        form = ctx.values.get(output_name) if output_name else None
        if form is None:
            (directory / "result.json").write_text(
                json.dumps({"kind": "none", "export": _jsonable(export)}), encoding="utf-8")
            return
        if isinstance(form, FileArtifact):
            result = {"kind": "file", "format": form.format,
                      "files": {str(key): str(value) for key, value in form.files.items()},
                      "info": _jsonable(form.info),
                      "fingerprints": {str(key): dict(value)
                                        for key, value in form.fingerprints.items()},
                      "export": _jsonable(export)}
        else:
            import numpy as np
            np.save(directory / "output.npy", np.asarray(form.data))
            result = {"dims": list(form.dims), "labels": {k: dict(v) for k, v in form.labels.items()},
                      "info": _jsonable(form.info), "axis_info": _jsonable(form.axis_info),
                      "export": _jsonable(export)}
    except Exception as exc:  # noqa: BLE001 - returned to the parent process
        traceback.print_exc(file=sys.stderr)
        message = str(exc)
        if type(exc).__name__ == "StepError":
            message = str(exc)
        result = {"error": message}
    (directory / "result.json").write_text(json.dumps(result), encoding="utf-8")


def _jsonable(value):
    from operonsi.environments import _jsonable as encode
    return encode(value)


if __name__ == "__main__":
    main()
