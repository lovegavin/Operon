"""Stored file inventories and explicit capsule export through stdio MCP."""
import asyncio
import threading
from pathlib import Path

import pytest

from src.web.service import JobService, write_json
from test_analysis_stdio_live import CSV, live_root, stdio


def _service(tmp_path):
    service = JobService.__new__(JobService)
    service.root = tmp_path
    service.directory = tmp_path / ".studio"
    service.jobs_dir = service.directory / "jobs"
    service.jobs_dir.mkdir(parents=True)
    output = tmp_path / "task1" / "results" / "job1"
    (output / "runs").mkdir(parents=True)
    (output / "a.csv").write_text("x,y\\n1,2\\n", encoding="utf-8")
    (output / "runs" / "events.jsonl").write_text("{}\\n", encoding="utf-8")
    service.jobs = {}
    write_json(service.jobs_dir / "job1" / "job.json",
               {"id": "job1", "status": "complete", "output_dir": str(output)})
    service.lock = threading.RLock()
    return service, output


def test_result_files_list_nested_and_total(tmp_path):
    service, _ = _service(tmp_path)
    listing = service.result_files("job1")
    assert [item["path"] for item in listing["files"]] == ["a.csv", "runs/events.jsonl"]
    assert listing["total_bytes"] == sum(item["bytes"] for item in listing["files"])


def test_result_path_returns_file_bytes(tmp_path):
    service, output = _service(tmp_path)
    path = service.result_path("job1", "a.csv")
    assert Path(path).read_bytes() == (output / "a.csv").read_bytes()


def test_result_file_alias_returns_same_owned_file(tmp_path):
    service, output = _service(tmp_path)
    assert service.result_file('job1', 'a.csv').read_bytes() == (output / 'a.csv').read_bytes()


def test_result_path_rejects_traversal_and_absolute(tmp_path):
    service, _ = _service(tmp_path)
    with pytest.raises(ValueError):
        service.result_path("job1", "../secret.txt")
    with pytest.raises(ValueError):
        service.result_path("job1", str(tmp_path / "secret.txt"))
    with pytest.raises(KeyError):
        service.result_path("job1", "missing.csv")


def test_std_io_export_matches_cli_history_and_http_bytes(live_root):
    accounts, base, cli, api = live_root
    key = accounts.issue_mcp_key("agent1", scope="analysis.*")
    result = cli("group", csv=CSV, group="门店", value="收入")
    target = {"capsule": result["capsule_id"], "run": result["run_id"]}

    async def fetch():
        async with stdio(base, key["key"]) as (session, call):
            names = {tool.name for tool in (await session.list_tools()).tools}
            assert "analysis__export" in names and "operonsi_download_results" not in names
            assert await call("result", **target) == result
            return await call("export", **target)

    try:
        bundle = asyncio.run(asyncio.wait_for(fetch(), 45))
        assert set(bundle["files"]) == {"chart.svg", "report.txt"}
        assert "groups.json" not in bundle["files"]
        assert bundle == cli("export", **target) == api("export", **target)
    finally:
        accounts.revoke_mcp_key(key["key_id"])
