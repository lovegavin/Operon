"""Exercise the installed catalog under docs/protocol/operator-library.md."""

from base64 import b64encode
import json
import os
from pathlib import Path

import pytest

from operonsi import analysis, mcp_server
from operonsi.libraries import list_libraries
from scripts.verify_operator_assets import inventory
from test_studio_account_roles_live import SCENARIO
from test_studio_analysis_live import live_studio, studio_chrome
from test_web_v0 import env, _owner_headers


@pytest.fixture
def distributions(tmp_path, monkeypatch):
    directory = os.getenv("OPERONSI_TEST_WORKSPACE_LIBRARIES")
    if not directory:
        pytest.skip("Set OPERONSI_TEST_WORKSPACE_LIBRARIES to the independent operator distribution")
    monkeypatch.setattr(analysis, "TABLES", tmp_path / "empty" / "tables")
    folder = Path(directory)
    groups = {}
    for (name, version, op), item in inventory(folder).items():
        group = groups.setdefault(item["wheel"], dict(name=name, version=version, operators=[],
                                                       digest=item["wheel_sha256"]))
        assert (name, version) == (group["name"], group["version"])
        group["operators"].append(op)
    return [dict(item, filename=key, data=b64encode((folder / key).read_bytes()).decode("ascii"))
            for key, item in groups.items()]


def _scenario(request):
    bundles = request.getfixturevalue("distributions")
    return "/* canvas */ const packages = " + json.dumps(bundles) + ";\n" + SCENARIO + r"""
  check(!q('#analysis-example,#library-tables,#analysis-install,#operator-install,#token-example') &&
        !field('csv').value && !field('group').value && !field('value').value, 'no tutorial or example');
  await workspacePage('libraries');
  check(!visible(q('#library-install')) && !q('[data-uninstall]'), 'read-only account');
  await logout();
  win.location.hash = '#/canvas';
  await login('Owner', 'canvas');
  await workspacePage('libraries');
  const rows = () => [...doc.querySelectorAll('#library-rows [data-uninstall]')];
  const row = pkg => rows().find(e => e.dataset.uninstall === pkg.name && e.dataset.version === pkg.version);
  const confirm = async () => {
    await wait('confirm', () => q('#credential-dialog').open);
    approve('Owner');
  };
  check(visible(q('#library-install')) && !rows().length, 'empty workspace');
  const installed = [];
  for (const pkg of packages) {
    const files = new win.DataTransfer();
    const bytes = Uint8Array.from(atob(pkg.data), c => c.charCodeAt(0));
    files.items.add(new win.File([bytes], pkg.filename));
    q('#library-picker').files = files.files;
    q('#library-picker').dispatchEvent(new win.Event('change'));
    await wait('stage ' + pkg.name, () => q('#library-file').value.endsWith(pkg.filename));
    q('#library-install').click();
    await confirm();
    await wait('install ' + pkg.name, () => row(pkg));
    check(row(pkg).closest('tr').textContent.includes(pkg.digest.slice(0,24)), 'displayed digest');
    installed.push(pkg.name);
  }
  await workspacePage('assets');
  const picker = q('#asset-plan-library');
  await wait('all workspace libraries', () => picker.options.length === packages.length && picker.value);
  const plans = {};
  for (const pkg of packages) {
    const value = JSON.stringify([pkg.name,pkg.version,pkg.digest]);
    picker.value = value;
    check(picker.value === value, 'exact selection ' + pkg.name);
    picker.dispatchEvent(new win.Event('change', {bubbles:true}));
    const ids = () => [...doc.querySelectorAll('#asset-operators [data-asset-operator]')].map(b => b.value).sort();
    await wait('operators ' + pkg.name, () => JSON.stringify(ids()) === JSON.stringify(pkg.operators.sort()));
    plans[pkg.name] = ids();
  }
  await observe({probe:'installed', installed, plans});
  await workspacePage('libraries');
  for (const pkg of packages) {
    await wait('before removal', () => row(pkg));
    row(pkg).click();
    await confirm();
    await wait('uninstall ' + pkg.name, () => !row(pkg));
  }
  await observe({approvals, remaining:rows().length});
"""


@pytest.mark.parametrize("live_studio", [_scenario], indirect=True, ids=["workspace-wheels"])
def test_browser_upload_and_remove_every_library(distributions, live_studio, tmp_path, record_property):
    observed, resume, _, _ = live_studio
    report = observed.get(timeout=180)
    assert report.get("installed") == [p["name"] for p in distributions], report
    assert report["plans"] == {p["name"]: sorted(p["operators"]) for p in distributions}
    rows = list_libraries(tmp_path / "data")
    assert {r["digest"] for r in rows} == {pkg["digest"] for pkg in distributions}
    catalog = analysis.discover(data=tmp_path / "data")
    assert not catalog.get("unsupported_operators") and not catalog.get("ambiguous_operators")
    assert len(catalog["operators"]) == sum(len(p["operators"]) for p in distributions)
    resume.set()
    final = observed.get(timeout=180)
    assert final == dict(approvals=[f"library-installer.{action}" for action in ["install", "uninstall"]
                                   for _ in distributions], remaining=0), final
    assert not list_libraries(tmp_path / "data") and not analysis.discover(data=tmp_path / "data")["operators"]
    record_property("browser_import", json.dumps(dict(report, **final, digests=[r["digest"] for r in rows])))


def test_mcp_installs_identical_http_uploads(distributions, env, record_property):
    root, accounts, web = env
    headers = _owner_headers(web)
    key = accounts.issue_mcp_key("owner")["key"]

    def change(action, **arguments):
        command = "library-installer." + action
        grant = web.post("/api/elevated", headers=headers,
                         json={"password": "owner-pass-1", "purpose": command}).raise_for_status().json()
        return mcp_server.dispatch_tool(root, key, command, dict(arguments, ticket=grant["ticket"]))

    from base64 import b64decode
    for pkg in distributions:
        uploaded = web.post("/api/packages/stage", params={"name": pkg["filename"]}, headers=headers,
                            content=b64decode(pkg["data"])).raise_for_status().json()
        installed = change("install", file=uploaded["path"])
        assert installed.get("digest") == pkg["digest"], installed
    listing = web.get("/api/libraries", headers=headers).raise_for_status().json()["result"]
    assert listing == mcp_server.dispatch_tool(root, key, "library-installer.list", {})
    assert {r["digest"] for r in listing["libraries"]} == {pkg["digest"] for pkg in distributions}
    for pkg in distributions:
        result = change("uninstall", name=pkg["name"], version=pkg["version"])
        assert result.get("action") == "library_uninstall", result
    assert not list_libraries(root / "data")
    record_property("mcp_import", json.dumps([p["digest"] for p in distributions]))
