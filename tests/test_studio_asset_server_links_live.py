"""Studio link selection on the serving root. See docs/protocol/remote-connection.md."""

import json
import os

import pytest

from operonsi import analysis
from operonsi.assets import plan, saved
from test_stage_table_file import RAW
from test_studio_analysis_live import live_studio, studio_chrome


PICK = r"""
  await observe({probe:'prepare'});
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const modal = () => q('#server-input-picker[open]');
  const browse = () => q('[data-asset-resource-browse]');
  const edit = () => q('[data-asset-resource-edit="1"]');
  const save = () => q('#asset-plan-save');
  const selected = () => q('#asset-rs-path')?.value;
  const send = win.fetch.bind(win), saves = [], pages = [], writes = [];
  win.fetch = async (url, options) => {
    const response = await send(url, options);
    if (String(url).startsWith('/api/asset-files?')) {
      const body = await response.clone().json();
      check(body.ok && body.entries.every(row =>
        Object.keys(row).sort().join() === 'bytes,is_dir,name,path'), 'directory metadata only');
      pages.push({path:body.path, count:body.entries.length});
    }
    if (url === '/api/asset-plans/save') {
      const {plan, target} = JSON.parse(options.body);
      const body = await response.clone().json();
      saves.push({status:response.status, target, error:body.error?.code,
        source:plan.entries[1].sources[0], plan_id:body.plan?.plan_id, digest:body.plan?.content_sha256});
    }
    if (url === '/api/tasks' || url === '/api/plans' ||
        (url === '/api/execute' && JSON.parse(options.body).command === 'analysis.stage-file')) writes.push(url);
    return response;
  };
  await workspacePage('assets');
  const open = () => q('#asset-saved-rows [data-asset-plan-action="edit"]');
  await wait('personal plan', () => open() && !open().disabled);
  open().click();
  await wait('asset editor', () => edit() && !edit().disabled);
  check(q('#asset-plan-run').hidden, 'ordinary account cannot deploy');
  edit().click();
  check(browse() && !browse().disabled && !selected(), 'server picker available for new link');
  browse().click();
  const ready = () => modal() && !modal().querySelector('[data-refresh]').disabled;
  await wait('host root', ready);
  check(!modal().querySelector('select, [data-folders]'), 'no location or directory choices');
  navigateServer(modal().querySelector('[data-address]').value + nativeSep + '共享文件');
  const file = () => [...modal().querySelectorAll('.asset-file-name')].find(el => el.textContent === FILE_LABEL);
  await wait('visible server file', () => ready() && file());
  file().click();
  await wait('path entered', () => !modal() && selected());
  const chosen = selected();
  check(!saves.length && !writes.length, 'selection alone does not write');
  await observe({probe:'revoke', chosen, pages});
  save().click();
  await wait('server denied save', () => saves.length === 1 && !save().disabled);
  check(q('#asset-plan-edit-status').classList.contains('error'), 'visible rejection');
  await observe({probe:'restore', save:saves[0]});
  save().click();
  await wait('save succeeds', () => saves.length === 2 && !save().disabled);
  check(!q('#asset-plan-edit-status').classList.contains('error'), 'successful save');
  q('#asset-editor-close').click();
  q('#asset-saved-refresh').click();
  await wait('saved plan reloaded', () => open() && !open().disabled);
  open().click();
  await wait('reopened', () => edit() && !edit().disabled);
  edit().click();
  check(selected() === chosen && !writes.length, 'exact path retained with no deployment');
  await observe({saved:saves[1], writes});
"""


NAMES = ["地区 表.csv"]
if os.name == "posix":
    NAMES.append("地区 表.csv ")


@pytest.mark.parametrize(("live_studio", "name"),
                         [pytest.param(PICK.replace("FILE_LABEL", json.dumps(name)), name,
                                       id="trailing-space" if name.endswith(" ") else "server-link")
                          for name in NAMES], indirect=["live_studio"])
def test_personal_link_save_rechecks_permission_and_retains_exact_path(live_studio, name, tmp_path, record_property):
    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=35) == {"probe": "prepare"}
    data = accounts.data_root
    actor, = accounts.list(only="alice")
    workspace = analysis.Workspace(data, actor, root=tmp_path)
    access = saved.PlanAccess(accounts, actor, saved.local_identity(tmp_path, data), root=tmp_path)
    original = workspace.asset_plan(access.creator(), names=["table.m49_region"], version="1.4.2")
    saved.import_plan(data, original, access)
    path = plan.plan_path(data, original["plan_id"])
    before = path.read_bytes()
    from operonsi.file_browse import workspace_root
    folder = workspace_root(workspace) / "共享文件"
    folder.mkdir(mode=0o700, parents=True)
    source = folder / name
    if name.endswith(" "):
        (folder / name.rstrip()).write_bytes(b"different file")
    source.write_bytes(RAW)
    resume.set()
    selection = observations.get(timeout=45)
    assert selection.get("probe") == "revoke" and selection["chosen"] == str(source), selection
    assert selection["pages"][-1] == {"path": str(folder), "count": len(list(folder.iterdir()))}
    assert path.read_bytes() == before
    source.rename(folder / "offline")
    resume.set()
    rejected = observations.get(timeout=30)
    assert rejected.get("probe") == "restore", rejected
    link = {"kind": "local", "mode": "hardlink", "path": str(source)}
    assert rejected["save"]["error"] == "asset_path_denied" and rejected["save"]["source"] == link
    assert 400 <= rejected["save"]["status"] < 500 and path.read_bytes() == before
    (folder / "offline").rename(source)
    resume.set()
    result = observations.get(timeout=40)
    checked = plan.load_plan(path)
    assert result.get("writes") == [], result
    assert result["saved"] == {"target": "local", "status": 200, "source": link,
                               "plan_id": original["plan_id"], "digest": checked["content_sha256"]}
    assert checked["entries"][1]["sources"] == [link, *original["entries"][1]["sources"]]
    assert checked["entries"][0] == original["entries"][0]
    assert not (data / "assets/store.json").exists() and source.stat().st_nlink == 1
    record_property("studio_link", json.dumps({
        "plan": checked["plan_id"], "content": checked["content_sha256"], "directory_reads": len(selection["pages"]),
        "rejection": rejected["save"]["error"], "retried": result["saved"]["status"],
        "exact_path_reopened": True, "deployed": False,
    }))
