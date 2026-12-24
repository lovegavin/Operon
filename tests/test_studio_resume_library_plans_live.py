"""Reopen saved library selections in Studio under docs/protocol/asset-plan.md."""

import json
from types import SimpleNamespace

import httpx
import pytest

from operon import command_tasks
from test_asset_install_cli import local_mirror
from test_library_plan_labels import _list, _reports
from test_selected_library_assets import _resolve
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_library_supply_live import PICK, two_versions


REOPEN = PICK + r"""
  const rows = () => [...doc.querySelectorAll('#asset-saved-rows .asset-plan-row')];
  const requests = [], inventories = [];
  win.fetch = async (url, options) => {
    if (url === '/api/execute') {
      const item = JSON.parse(options.body);
      if (item.command === 'analysis.verify-assets') requests.push(item.args);
    }
    const reply = await send(url, options);
    if (url === '/api/asset-plans') {
      const value = await reply.clone().json();
      inventories.push(value.library_plans || []);
    }
    return reply;
  };
  const edit = row => row.querySelector('[data-asset-plan-action="edit"]');
  const reopen = async user => {
    await logout();
    check(!rows().length && !q('#asset-editor-title').textContent && !q('#asset-verification').textContent,
      'signed out');
    win.location.hash = '#/analysis';
    await login(user);
    await open();
  };
  const snapshot = () => rows().map(row => ({id:row.dataset.planId, text:row.innerText}));
  await observe({probe:'seed'});
  for (const version of ['1.9.0', '1.10.0']) {
    selectLibrary(version);
    await loaded();
    for (const box of boxes()) if (!box.value.endsWith('.empty')) box.click();
    q('#asset-resolve-library').click();
    await wait('saved ' + version, () => !q('#asset-resolve-library').disabled &&
      q('#asset-plan-edit-summary').innerText.includes(version) && !q('#asset-plan-editor').hidden);
  }
  await reopen('Alice');
  changeLanguage('en');
  const en = snapshot();
  changeLanguage('zh');
  const zh = snapshot();
  await observe({probe:'saved',en,zh,labels:inventories.at(-1)});
  const read = async (account, version, operators, entries, admin=false) => {
    const matches = rows().filter(row => {
      const text = row.innerText;
      return text.includes(account) && text.includes(version) &&
        ['count','total'].every(name => text.includes('sample-sales.' + name) === operators.includes(name));
    });
    check(matches.length === 1, 'select using the visible library, version and operators');
    const selected = matches[0], id = selected.dataset.planId;
    check(!edit(selected).disabled && selected.innerText.includes(id), 'full plan ID');
    edit(selected).click();
    await wait('selected editor', () => !q('#asset-plan-editor').hidden);
    check(q('#asset-editor-title').innerText.endsWith(id),
          'selected plan ' + id.slice(0,6) + ' got ' + q('#asset-editor-title').innerText.slice(0,19));
    check(q('#asset-plan-edit-summary').innerText.includes(version), 'correct saved plan');
    check(q('#asset-plan-edit-summary').innerText.includes(account), 'correct plan author');
    check(q('#asset-plan-run').hidden === !admin, 'deployment visibility');
    const versions = [...q('#asset-dep-version-filter').options].filter(item => item.value);
    check(versions.length === 1 && versions[0].text === 'sample-sales ' + version, 'library filter');
    check(!q('#asset-verification [data-asset-check]'), 'old verification cleared');
    const before = requests.length;
    q('#asset-plan-verify').click();
    await wait('checked exact plan', () => doc.querySelectorAll('#asset-verification [data-asset-check="missing"]').length === entries);
    check(requests.length === before+1 && requests.at(-1).plan_id === id, 'exact verification reference');
    q('#asset-deps-list [data-asset-dep-view]').click();
    for (const lang of ['zh','en']) {
      changeLanguage(lang);
      const prefix = lang === 'zh' ? '实现版本 ' : 'Implementation version ';
      for (const badge of doc.querySelectorAll('#asset-deps-list .asset-dep-version, #asset-dep-editor-title')) {
        check(badge.innerText.includes('sample-sales ' + version) && badge.innerText.includes(prefix + '1.2.0'),
              'implementation and library versions ' + badge.innerText);
      }
      check(q('#asset-verification').innerText.includes(lang === 'zh' ? '0 / ' + entries : '0 of ' + entries),
            'translated verification');
      for (const width of [320,390,1024]) {
        win.frameElement.width = width;
        const page = doc.documentElement;
        check(page.scrollWidth <= page.clientWidth + 1, 'page width ' + width);
        check(rows().every(row => row.scrollWidth <= row.clientWidth + 1), 'row width ' + width);
      }
    }
    return id;
  };
  const old = await read('alice','1.9.0',['count','total'],3);
  selectLibrary('1.10.0');
  await loaded();
  check(q('#asset-editor-title').innerText.endsWith(old) && q('#asset-plan-edit-summary').innerText.includes('1.9.0'),
        'choosing a different release does not relabel the open plan');
  await read('alice','1.10.0',['count','total'],3);
  await read('alice','1.9.0',['count'],2);
  await read('alice','1.9.0',['total'],2);
  await reopen('Curator');
  const admin = inventories.at(-1);
  check(rows().length === 5, 'admin sees all plans');
  check(old === await read('alice','1.9.0',['count','total'],3,true), 'admin reviews the exact plan');
  const other = await read('bob','1.9.0',['count','total'],3,true);
  await reopen('Bob');
  check(rows().length === 1 && rows()[0].dataset.planId === other && !q('#page-assets').textContent.includes(old),
        'previous account cleared');
  check(other === await read('bob','1.9.0',['count','total'],3), 'own plan');
  await observe({admin,bob:inventories.at(-1),requests});
"""


@pytest.mark.parametrize("live_studio", [REOPEN], indirect=True, ids=["resume-library"])
def test_studio_reopens_exact_saved_library_selection(two_versions, live_studio, tmp_path, record_property):
    observations, resume, accounts, origin = live_studio
    assert observations.get(timeout=45) == {"probe": "seed"}
    accounts.create("curator", "admin", password="Curator-Test-12345")
    for name in ("count", "total"):
        _resolve(tmp_path, user="alice", version="1.9.0", operators=name)
    bob = _resolve(tmp_path, user="bob", version="1.9.0", operators="count,total")["plan"]
    resume.set()
    saved = observations.get(timeout=45)
    assert saved.get("probe") == "saved", saved
    record_property("saved_rows", json.dumps(saved, ensure_ascii=False))
    assert bob["plan_id"] not in str(saved)
    with httpx.Client(base_url=origin, timeout=30, trust_env=False) as client:
        response = client.post("/api/auth/login", json={"account": "alice", "password": "Alice-Test-12345"})
        actor = SimpleNamespace(root=tmp_path, client=client, token=response.raise_for_status().json()["token"])
        try:
            listed, http, mcp = _reports(actor, accounts)
            assert saved["labels"] == listed["library_plans"] == http["library_plans"] == mcp["library_plans"]
        finally:
            accounts.logout(actor.token)
    labels = {row["plan_id"]: row for row in listed["library_plans"]}
    assert len(labels) == 4
    for lang in ("en", "zh"):
        assert {row["id"] for row in saved[lang]} == labels.keys()
        for row in saved[lang]:
            label = labels[row["id"]]
            assert label["library"] in row["text"] and label["library_version"] in row["text"], row["text"]
            assert all(name in row["text"] and version in row["text"] for name, version in label["operators"].items())
    resume.set()
    checked = observations.get(timeout=65)
    assert "requests" in checked, checked
    all_plans = _list(tmp_path, "curator", "admin")
    assert checked["admin"] == all_plans["library_plans"]
    assert checked["bob"] == _list(tmp_path, "bob")["library_plans"]
    assert {row["plan_id"] for row in checked["admin"]} == labels.keys() | {bob["plan_id"]}
    assert len(checked["requests"]) == 7
    refs = {ref["plan_id"]: ref for ref in all_plans["verification_refs"]}
    assert {ref["plan_id"] for ref in checked["requests"]} == refs.keys()
    assert all(ref == refs[ref["plan_id"]] for ref in checked["requests"])
    assert not two_versions[1] and not command_tasks.list_tasks(tmp_path / "data")
    record_property("checks", json.dumps(checked))


UNAVAILABLE = PICK + r"""
  await observe({probe:'prepare'});
  const rows = () => [...doc.querySelectorAll('#asset-saved-rows .asset-plan-row')];
  q('#asset-saved-refresh').click();
  await wait('saved selections', () => rows().length === 2 && !q('#asset-saved-warning').hidden);
  const available = rows().find(row => row.innerText.includes('1.10.0'));
  const other = rows().find(row => row !== available);
  check(available && other && !other.innerText.includes('1.9.0'), 'only confirmed library labels');
  for (const code of ['zh','en']) {
    changeLanguage(code);
    const current = rows().find(row => row.dataset.planId === other.dataset.planId);
    check(current.innerText.includes(code === 'en' ? 'Library unconfirmed' : '无法核对算子库'), 'missing release');
    check(!q('#asset-saved-warning').hidden, 'partial list');
  }
  const id = other.dataset.planId;
  q('.asset-manual-load').open = true;
  q('#asset-saved-id').value = id;
  q('#asset-saved-load').click();
  await wait('by ID', () => q('#asset-editor-title').innerText.includes(id));
  q('#asset-plan-verify').click();
  await wait('read by ID', () => q('#asset-verification').innerText.includes('0 of 2 verified'));
  await observe({id,available:available.dataset.planId});
"""


@pytest.mark.parametrize("live_studio", [UNAVAILABLE], indirect=True, ids=["uninstalled"])
def test_studio_only_labels_confirmed_releases_and_keeps_explicit_plan_ids(two_versions, live_studio, tmp_path):
    from operon.libraries import uninstall_library
    from sales_library import NAME

    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=45) == {"probe": "prepare"}
    older, newer = [_resolve(tmp_path, operators="count", version=v)["plan"] for v in ("1.9.0", "1.10.0")]
    uninstall_library(accounts.data_root, NAME, "1.9.0")
    result = _list(tmp_path)
    assert result["plans_incomplete"] and [x["plan_id"] for x in result["library_plans"]] == [newer["plan_id"]]
    resume.set()
    assert observations.get(timeout=45) == {"id": older["plan_id"], "available": newer["plan_id"]}
    assert not two_versions[1] and not command_tasks.list_tasks(accounts.data_root)
