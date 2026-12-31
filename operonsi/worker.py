# Installed worker entry point; scripts/run.py is a source compatibility wrapper.
"""Execute a task described by task.yaml."""

from __future__ import annotations

import os
import argparse
from pathlib import Path

from operonsi.run_log import RunLog  # stdlib only, before engine imports
from operonsi.bytecode import io_path
from operonsi.job_paths import ensure_run_skeleton, install_write_guard, run_environment


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task_dir", type=Path)
    parser.add_argument("--check", action="store_true", help="Validate metadata, parameters and paths without reading data or executing operators")
    parser.add_argument("--memory-mb", type=float, help="Managed data + workspace budget in MiB")
    parser.add_argument("--process-memory-mb", type=float, help="RSS admission limit in MiB")
    parser.add_argument("--disk-mb", type=float, help="Run-local spill quota in MiB")
    parser.add_argument("--output", type=Path, help="Result directory (defaults to the task directory)")
    parser.add_argument("--run-dir", type=Path, help="Run directory owning graphs/, results/, work/, reports/, figures/")
    parser.add_argument("--cache-dir", help="Spill parent directory")
    parser.add_argument("--no-auto-spill", action="store_true")
    args = parser.parse_args(argv)
    task_dir = args.task_dir.resolve()
    out_dir = args.output.resolve() if args.output else task_dir / "output"
    run_dir = args.run_dir.resolve() if args.run_dir else out_dir.parent
    run_paths = ensure_run_skeleton(run_dir)
    if not args.check:
        # The engine's own bridge scratch (``envbridge-*``) lives in the job
        # temp directory, which is not the results run directory; allow the
        # inherited temp roots so legitimate scratch writes are not refused.
        scratch = tuple(os.environ.get(name) for name in ('TEMP', 'TMP', 'TMPDIR'))
        install_write_guard(run_dir, allow=scratch)
        for name, value in run_environment(run_dir).items():
            os.environ.setdefault(name, value)
        try:
            os.chdir(run_paths["work_dir"])
        except OSError:
            pass
    if args.check:
        import json
        from src.task.manifest import load_manifest
        from src.task.check import check_manifest
        report = check_manifest(task_dir, load_manifest(task_dir / 'task.yaml'))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print('CHECK OK' if report['ok'] else 'CHECK FAILED')
        raise SystemExit(0 if report['ok'] else 2)
    overrides = {key: value for key, value in (("budget_mb", args.memory_mb),
                 ("process_limit_mb", args.process_memory_mb), ("disk_limit_mb", args.disk_mb),
                 ("cache_dir", args.cache_dir)) if value is not None}
    execute_task(task_dir, out_dir, overrides=overrides, no_auto_spill=args.no_auto_spill)


def execute_task(task_dir, out_dir, *, overrides=None, no_auto_spill=False, use_bridge=False, native_runtime=None):
    """Common worker bootstrap, including frozen plugins and failure logs."""
    task_dir, out_dir = Path(task_dir).resolve(), Path(out_dir).resolve()
    run_log = RunLog(out_dir)
    run_log.event("worker_started", message="Loading the analysis engine")
    ctx = None
    try:
        plugin_lock = task_dir / "plugins.lock.json"
        # A frozen generation must not eagerly import a source file currently
        # being edited (or containing a failed hot-update candidate).
        if native_runtime is not None:
            os.environ['OPERONSI_REGISTRY_MAINTENANCE'] = '1'
        elif io_path(plugin_lock).is_file():
            os.environ["OPERONSI_REGISTRY_MAINTENANCE"] = "1"
            import json
            from operonsi.targets import activate
            activate(json.loads(io_path(plugin_lock).read_text(encoding='utf-8')))
        from src.task import Context, load_manifest, run
        manifest = load_manifest(task_dir / "task.yaml")
        from operonsi.storage.inputs import verify_execution_inputs
        verify_execution_inputs(manifest, root=task_dir)
        if native_runtime is not None:
            from operonsi.execution.native_bootstrap import register_native_runtime
            register_native_runtime(native_runtime, manifest)
        elif io_path(plugin_lock).is_file():
            import json
            from operonsi.plugins import load_runtime
            lock = json.loads(io_path(plugin_lock).read_text(encoding="utf-8"))
            if lock.get('bundled_updates'):
                message = 'Updated bundled source pins for this new run; historical job locks were preserved.'
                print('[OperonSI] ' + message, flush=True)
                run_log.event('bundled_pins_updated', message=message, updates=lock['bundled_updates'])
            if lock.get('library_pin_updates'):
                message = 'Resolved library source pins to verified installed wheels; historical jobs were preserved.'
                print('[OperonSI] ' + message, flush=True)
                run_log.event('library_pins_resolved', message=message, updates=lock['library_pin_updates'])
            load_runtime(lock, manifest)
        if overrides or no_auto_spill:
            memory = manifest.setdefault("runtime", {}).setdefault("memory", {})
            memory.update(overrides or {})
            memory["enabled"] = True
            if no_auto_spill:
                memory["auto_spill"] = False
        if use_bridge:
            from operonsi.execution.context_bridge import ContextBridge
            bridge = ContextBridge(task_dir, manifest, out_dir=out_dir, run_log=run_log)
            ctx = bridge.context
            bridge.register_sources()
            bridge.run()
        else:
            ctx = Context(task_dir, manifest, run_log=run_log, out_dir=out_dir)
            for name, spec in manifest["sources"].items():
                ctx.register_source(name, spec)
            run(ctx, manifest["steps"])
        if manifest.get("runtime", {}).get("exchange_outputs"):
            from operonsi.exchange import export_outputs
            export_outputs(ctx)
    except BaseException as exc:
        if ctx is None:
            run_log.bootstrap_failure(task_dir, exc)
        else:
            ctx._run_status, ctx._run_error = "failed", exc
        raise
    finally:
        try:
            if ctx is not None:
                ctx.finalize()
        finally:
            run_log.close()

    print("Task finished")
    print(f"  summary : {ctx.out_dir / 'run_summary.txt'}")
    print(f"  json    : {ctx.out_dir / 'run_summary.json'}")


if __name__ == "__main__":
    main()
