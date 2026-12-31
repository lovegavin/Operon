"""Generic file operations must respect docs/protocol/asset-plan.md."""
from hashlib import sha256

import pytest

from test_workspace_contract_review import site


@pytest.mark.parametrize("raw", [
    b" " * 256 + b'{"schema":"asset-plan/1"}',
    b"\xef\xbb\xbf" + b"\n" * 65536 + b'{"schema":"asset-plan"}',
    '{"schema":"asset-plan"}'.encode("utf-16"),
], ids=["space-prefix", "bom-long-prefix", "utf16"])
def test_plan_exchange_rejected_regardless_of_formatting_or_extension(site, raw):
    assert site.upload("data.csv", raw).status_code == 403
    assert site.upload("data.csv", raw, directory="@root/operator-packages", auth=site.owner).status_code == 403
    original = site.upload("ordinary.txt", b"original").raise_for_status().json()
    path = original["path"]
    if b"\x00" not in raw:
        args = {"path": path, "sha256": original["sha256"]}
        reply = site.client.put("/api/workspace/text", params=args, content=raw, headers=site.alice)
        assert reply.status_code == 403
        assert site.request("workspace.edit", **args, content=raw.decode()).status_code == 403
        assert site.download(path).content == b"original"
    # Existing out-of-band materials grant no authority for plan exchange.
    (site.workspace / "data/ordinary.txt").write_bytes(raw)
    assert site.download(path).status_code == 403
    assert site.request("workspace.text", path=path, mode="head").status_code == 403
    assert site.request("workspace.paste", sources=[path], destination="~/graphs/").status_code == 403
    assert site.request("workspace.change", action="rename", path=path, name="renamed.json").status_code == 403
    assert site.request("workspace.edit", path=path, sha256=sha256(raw).hexdigest(), content="replace").status_code == 403
    site.call("workspace.change", action="delete", path=path)
    assert site.download(path).status_code == 404
