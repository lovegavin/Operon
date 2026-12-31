"""JSON report descriptors for original tool outputs (no new SDK dependency)."""
import tempfile
from pathlib import Path
from uuid import uuid4
try:
    from operonsi.bytecode import io_path
except ImportError:  # legacy application (<=3.1.0)
    from operonsi.bytecode import io_path


def output_directory(ctx, name):
    artifact_path = getattr(ctx, 'artifact_path', None)
    if callable(artifact_path):
        base = Path(artifact_path(f'{name}/{uuid4().hex}'))
    else:
        base = Path(getattr(ctx, 'task_dir', tempfile.gettempdir())) / 'artifacts' / name / uuid4().hex
    directory = base
    io_path(directory).mkdir(parents=True, exist_ok=True)
    return directory


DRIVE_ABSOLUTE = __import__('re').compile(r'^[A-Za-z]:[\\/]')


def step_output_directory(ctx, params, name):
    """Engine-owned directory for a step's native outputs.

    ``output_dir`` is optional. When omitted the step writes below the run's
    results directory. A value may only name a relative subdirectory; an
    absolute path or ``..`` escapes the run and is refused.
    """
    raw = str((params or {}).get("output_dir") or "").strip()
    base = output_directory(ctx, name)
    if not raw:
        return base
    candidate = Path(raw.replace("\\", "/"))
    if raw.startswith(("/", "\\", "~")):
        raise ValueError(
            f"{name}: output_dir must be a relative subdirectory inside the run; "
            f"omit it to use the engine directory, got {raw!r}"
        )
    if candidate.is_absolute() or DRIVE_ABSOLUTE.match(raw) or ".." in candidate.parts:
        raise ValueError(
            f"{name}: output_dir must be a relative subdirectory inside the run; "
            f"omit it to use the engine directory, got {raw!r}"
        )
    directory = base / candidate
    io_path(directory).mkdir(parents=True, exist_ok=True)
    return directory


def result_file(file_id, path, format, title=None):
    path = Path(path)
    return {'id': file_id, 'path': str(path), 'filename': path.name,
            'format': format, 'title': title or path.name, 'bytes': io_path(path).stat().st_size}


def remember_native(ctx, output_name, files):
    """Small per-run index; the producer report remains the isolation fallback."""
    artifacts = getattr(ctx, 'artifacts', None)
    if artifacts is None:
        return
    artifacts.setdefault('native_results', {})[output_name] = {
        'index': len(artifacts.get('exports', [])) + 1, 'files': files}
