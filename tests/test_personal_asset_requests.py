"""Explicit requests on the serving root under docs/protocol/identity.md."""

from copy import deepcopy
import json

import pytest

from operonsi import analysis, mcp_server
from operonsi.accounts import Accounts
from operonsi.assets import inspection, saved
from test_analysis_surfaces import analysts, Analyst
from test_asset_request_admin import _listed, _post, _save
from test_asset_request_workflow import _approve_and_deploy
from test_compute_asset_requests import _build
from test_studio_analysis_live import live_studio, studio_chrome


def _personal(accounts, username, capsule):
    data = accounts.data_root
    actor, = accounts.list(only=username)
    access = saved.PlanAccess(accounts, actor, saved.local_identity(data.parent, data), root=data.parent)
    ws = analysis.Workspace(data, actor, root=data.parent)
    source = ({"capsule": _build(ws)} if capsule else
              {"names": ["table.m49_region", "table.group", "chart.bar", "report.summary"], "version": "1.4.2"})
    return saved.import_plan(data, ws.asset_plan(access.creator(), **source), access)


@pytest.mark.parametrize("capsule", [False, True])
def test_personal_request_two_accounts(analysts, tmp_path, capsule):
    user, other = analysts
    data = tmp_path / "data"
    accounts = Accounts(data, tmp_path / "secrets")
    admin = Analyst(tmp_path, accounts, user.client, "curator", role="admin")
    doc = _personal(accounts, "alice", capsule)
    ref = inspection.reference(doc)
    assert admin.http("asset-requests") == {"requests": [], "incomplete": False}
    assert not _listed(admin) and not _listed(other)
    other.http("request-plan", error="asset_plan_not_found", **ref)
    admin.cli("request-plan", error="asset_plan_not_found", **ref)
    assert not mcp_server._scope_allows("analysis.*", "analysis.request-plan")
    replacement = deepcopy(doc)
    replacement["entries"][0]["sources"].insert(0, {"kind": "local", "mode": "hardlink", "path": "private.zip"})
    edited = _post(user, "asset-plans/save", plan=replacement).raise_for_status().json()["plan"]
    user.cli("request-plan", error="asset_plan_changed", **ref)
    assert not admin.http("asset-requests")["requests"]
    ref = inspection.reference(edited)
    receipt = user.http("request-plan", **ref)
    assert receipt == user.cli("request-plan", **ref) == user.mcp("request_plan", **ref)
    assert receipt["submitted"] is True
    assert not _listed(admin)
    row, = admin.mcp("asset_requests")["requests"]
    assert row["account"] == "alice" and row["request_id"] == receipt["request_id"]
    assert "run_id" not in row and row["source"] == ("capsule" if capsule else "library")
    detail = admin.cli("asset-requests", asset_request=row["request_id"])
    assert not any(s in str(detail) for s in ("private.zip", "account_created_at", "142,7", "created_by", "inputs/"))
    assert json.loads(detail["frozen_asset_plan"]["content"])["entries"] == doc["entries"]
    assert _post(user, "execute", command="analysis.asset-requests", args={}).status_code == 403
    admin.http("save-asset-request", error="asset_plan_changed", asset_request=row["request_id"],
               asset_plan_sha256="0"*64)
    copy = admin.http("save-asset-request", **_save(row))["plan"]
    assert copy["created_by"]["username"] == "curator" and copy["asset_request_id"] == row["request_id"]
    assert admin.cli("save-asset-request", **_save(row))["plan"] == copy
    assert [p["plan_id"] for p in _listed(user)] == [ref["plan_id"]]
    assert not (data / "assets/store.json").exists()
    _approve_and_deploy(admin, accounts, copy)
    assert user.http("verify-assets", **ref)["verified_count"] == 2
    marker, = (data / "asset-requests").glob("*.json")
    assert b"private.zip" not in marker.read_bytes()
    marker.write_bytes(b"{}")
    assert admin.cli("asset-requests") == {"requests": [], "incomplete": True}
    admin.http("save-asset-request", error="integrity_error", **_save(row))
    user.http("request-plan", error="integrity_error", **ref)


REQUEST_UI = r"""
  await observe({probe:'start'});
  const win=doc.defaultView, q=s=>doc.querySelector(s);
  win.frameElement.width = 1000;
  win.frameElement.height = 640;
  const row=()=>q('[data-asset-plan-action="request"]'), send=()=>q('#asset-plan-request');
  const list=q('#asset-requests-list'), panel=q('#asset-requests'), copy=q('#asset-requests-copy');
  const submissions=[], deploy=[];
  const previous=win.fetch.bind(win);
  win.fetch=async (url, init)=>{
    if (url==='/api/execute' && JSON.parse(init.body).command==='analysis.request-plan') submissions.push(JSON.parse(init.body).args);
    if (url==='/api/tasks' && init?.method==='POST' || url==='/api/plans' || url==='/api/elevated') deploy.push(url);
    return previous(url,init);
  };
  await workspacePage('assets');
  await wait('send request row',()=>row() && !row().disabled);
  check(panel.hidden && !submissions.length && row().textContent.includes('发送申请'), 'personal plan');
  let prompt;
  win.confirm = text=>{ prompt=text; return false; };
  row().click();
  check(prompt.includes('m49_regions') && !submissions.length,'cancellation');
  win.confirm = ()=>true;
  row().click();
  await wait('sent',()=>q('#asset-saved-status').textContent.includes('申请已发送'));
  const positions=[];
  for (const width of [1000, 390]) {
    win.frameElement.width = width;
    await wait('resized assets page',()=>win.innerWidth===width);
    win.scrollTo({top:0,behavior:'instant'});
    let settled=false;
    doc.addEventListener('scrollend',()=>{if(win.scrollY>0) settled=true;});
    q('[data-asset-plan-action="edit"]').click();
    await wait('request editor after scroll',()=>settled && send().checkVisibility() && !send().disabled);
    const r=send().getBoundingClientRect(), bar=q('.topbar').getBoundingClientRect();
    const target=doc.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
    check(send().closest('.asset-editor-head') && r.top>=bar.bottom && target===send(),
      'unobstructed Send request at '+width+'px, button '+r.top+', header '+bar.bottom);
    positions.push({width,top:r.top,headerBottom:bar.bottom});
    if (width===1000) q('#asset-editor-close').click();
  }
  q('[data-asset-resource-edit]').click();
  check(send().disabled && row().disabled, 'unsaved resource edit blocks both entry points');
  q('[data-asset-resource-cancel]').click();
  check(!send().disabled && !row().disabled, 'cancel editing restores both entry points');
  win.confirm = ()=>false;
  send().click();
  check(submissions.length===1, 'editor cancellation leaves the previous request alone');
  win.confirm = ()=>true;
  send().click();
  await wait('editor sent',()=>q('#asset-send-status').textContent.includes('申请已发送'));
  await logout();
  await login('Owner');
  await workspacePage('assets');
  await wait('admin inbox',()=>panel.checkVisibility());
  check(panel.open, 'administrator inbox visible on arrival');
  await wait('one request',()=>list.options.length===2 && !list.disabled);
  const label=list.options[1].text;
  check(label.includes('alice') && !row(), 'one request and no personal plan');
  list.value=list.options[1].value;
  list.dispatchEvent(new win.Event('change',{bubbles:true}));
  await wait('verified details',()=>copy.checkVisibility() && !copy.disabled);
  copy.click();
  await wait('open personal deployment copy',()=> q('#asset-plan-run').checkVisibility() &&
      !q('#asset-plan-run').disabled && q('#asset-requests-status').textContent.includes('另行确认'));
  check(!row() && send().hidden,'cannot resubmit a request copy');
  await observe({submissions,deploy,label,positions});
"""


@pytest.mark.parametrize("live_studio", [REQUEST_UI], indirect=True, ids=["send-request"])
@pytest.mark.parametrize("capsule", [False, True])
def test_local_studio_send_and_review(live_studio, capsule, record_property):
    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=35) == {"probe": "start"}
    doc = _personal(accounts, "alice", capsule)
    resume.set()
    result = observations.get(timeout=50)
    assert result.get("submissions") == [inspection.reference(doc)] * 2, result
    assert not result["deploy"]
    assert len(inspection.saved_inventory(accounts.data_root)[0]) == 2
    record_property("request", json.dumps(result, ensure_ascii=False))
