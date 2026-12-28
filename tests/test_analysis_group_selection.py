"""Check explicit, independent group requests over MCP under docs/protocol/graph.md."""

import asyncio
from hashlib import sha256
import json
from xml.etree import ElementTree

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest

from test_analysis_http_mcp import connect, gateway
from test_analysis_surfaces import provisioned


@pytest.mark.parametrize("gateway", [("@analysis", False)], indirect=True)
@pytest.mark.usefixtures("provisioned")
def test_group_selection_and_readback(gateway, record_property):
    config, _, _, _ = gateway
    raw = "地区,门店,销量,退货量,库存\n东,甲,2,1,99\n东,乙,6,1,98\n西,丙,7,0,92\n"
    expected = {"销量": [(2, 8, 4), (1, 7, 7)], "退货量": [(2, 2, 1), (1, 0, 0)]}

    async def exercise():
        async with httpx.AsyncClient(headers=config["headers"], trust_env=False) as client:
            async with streamable_http_client(config["url"], http_client=client) as (rx, tx, _):
                async with ClientSession(rx, tx) as session:
                    greeting = await session.initialize()
                    tools = {t.name: t for t in (await session.list_tools()).tools}
                    hint = tools["analysis__group"].description
                    assert set(tools["analysis__group"].inputSchema["required"]) == {"csv", "group", "value"}
                    assert "one call per explicitly requested combination" in greeting.instructions
                    assert "joint grouping" in greeting.instructions
                    assert "未指定的列" in hint and "先询问" in hint and "分别统计" in hint
                    listing = await session.call_tool("analysis__list", {})
                    assert json.loads(listing.content[0].text) == {"graphs": [], "capsules": []}
        runs = {}
        async with connect(config) as (_, call):
            for field, rows in expected.items():
                args = dict(group="地区", value=field, csv=raw, request_id="separate-" + str(len(runs)))
                run = await call("group", **args)
                assert run["status"] == "succeeded" and set(run["result"]) == {"chart", "report"}
                assert run == await call("group", **args)
                groups = run["steps"][0]["outputs"]["groups"]
                assert groups == [dict(group=region, count=n, sum=total, mean=mean)
                                  for region, (n, total, mean) in zip(["东", "西"], rows, strict=True)]
                labels = set(ElementTree.fromstring(run["result"]["chart"]).itertext())
                assert {f"{region}: {row[2]}" for region, row in zip(["东", "西"], rows, strict=True)} <= labels
                runs[field] = run
        assert len({r["run_id"] for r in runs.values()}) == len({r["capsule_id"] for r in runs.values()}) == 2
        async with connect(config) as (_, call):
            before = await call("list")
            assert len(before["capsules"]) == 2
            assert {tuple(v["runs"]) for v in before["capsules"]} == {(r["run_id"],) for r in runs.values()}
            for field, run in runs.items():
                found, = (await call("list", group="地区", value=field))["matches"]
                assert found["run_id"] == run["run_id"] and found["capsule_id"] == run["capsule_id"]
                assert await call("result", capsule=found["capsule_id"], run=found["run_id"]) == run
            for group, field in (("地区", "库存"), ("门店", "销量"), ("门店", "退货量")):
                assert (await call("list", group=group, value=field))["matches"] == []
            assert before == await call("list")
        record_property("group_selection", json.dumps(dict(
            input_csv=raw, group="地区", requested=list(expected), records=runs,
            greeting_sha256=sha256(greeting.instructions.encode()).hexdigest(), tool=hint,
            scripted=True, model_evaluated=False, acceptance=False), ensure_ascii=False, allow_nan=False))

    asyncio.run(asyncio.wait_for(exercise(), timeout=45))
