"""Narrow 5.13.1 fixes for the deadlock and unbounded jobs list found in the
MCP-only round.  Every edit is exact-match so the script refuses to apply on a
different tree."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def patch(path, old, new):
    file = ROOT / path
    text = file.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise SystemExit(f"{path}: expected exactly one match, found {text.count(old)}")
    file.write_text(text.replace(old, new), encoding="utf-8")
    print("patched", path)


patch(
    "src/web/storage.py",
    '        state["mutex"].acquire()\n',
    '        if not state["mutex"].acquire(timeout=min(float(self.timeout or 30), 30.0)):\n'
    "            raise TimeoutError(f'{self.path} is locked by another thread in this process')\n",
)

patch(
    "operonsi/dependencies.py",
    "        self.manager.state()\n        with self.manager.lock:\n",
    "        self.manager.state()\n"
    "        lock = self.manager.lock\n"
    "        lock.__enter__()\n"
    "        released = False\n"
    "        try:\n",
)

patch(
    "operonsi/dependencies.py",
    "                if repair:\n                    from operonsi.install_targets import repair_entries\n",
    "                if repair and failed:\n"
    "                    # Never hold the runtime transaction lock while an\n"
    "                    # isolated environment is prepared: that path takes its\n"
    "                    # own per-environment lock and can wait for minutes.\n"
    "                    lock.__exit__(None, None, None)\n"
    "                    released = True\n"
    "                if repair:\n"
    "                    from operonsi.install_targets import repair_entries\n",
)

patch(
    "operonsi/dependencies.py",
    "            finally:\n"
    "                process_context.cancel = previous_cancel\n"
    "                with self.lock:\n"
    "                    self.running = False\n"
    "            return self.snapshot()\n",
    "            finally:\n"
    "                process_context.cancel = previous_cancel\n"
    "                with self.lock:\n"
    "                    self.running = False\n"
    "        finally:\n"
    "            if not released:\n"
    "                lock.__exit__(None, None, None)\n"
    "        return self.snapshot()\n",
)

patch(
    "operonsi/control_api.py",
    "    def jobs(request: Request, limit: int = 0):\n"
    "        authorize(request)\n"
    "        jobs_list = application.jobs.list()\n"
    "        if isinstance(jobs_list, list) and limit > 0:\n"
    "            return jobs_list[:limit]\n"
    "        return jobs_list\n",
    "    def jobs(request: Request, limit: int = 200):\n"
    "        authorize(request)\n"
    "        jobs_list = application.jobs.list()\n"
    "        if isinstance(jobs_list, list):\n"
    "            return jobs_list[:max(0, min(int(limit), 1000))]\n"
    "        return jobs_list\n",
)
