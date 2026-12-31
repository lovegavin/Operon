"""Personal files and independent run history. See docs/protocol/security.md and capsule.md."""

import json
import os

import pytest

from operonsi import analysis
from operonsi.accounts import Accounts
from operonsi.file_browse import workspace_root
from test_managed_capsules import package
from test_studio_analysis_live import live_studio, studio_chrome


def prepare(request):
    root = request.getfixturevalue("tmp_path")
    accounts = Accounts(root / "data", root / "secrets")

    def user(name):
        return analysis.Workspace(accounts.data_root, accounts.list(only=name)[0], root=root)

    alice, bob, admin = user("alice"), user("bob"), user("owner")
    _, _, shared = package(admin, alice)
    home = workspace_root(bob)
    doc = alice.export_graph(json.dumps(analysis.discover()["example"]["graph"]))["document"]
    graph = json.loads(doc)
    graph["graph_id"] = "personal_test"
    folder = home / "graphs"
    (folder / "hello.opgraph").write_text(json.dumps(graph))
    (folder / "not-a-graph.txt").write_text(doc)
    (folder / "sub").mkdir()
    (folder / "sub/hello.opgraph").write_text(doc)
    for node in graph["nodes"]:
        node["operator"]["library_version"] = "99.0.0"
    (folder / "missing.opgraph").write_text(json.dumps(graph))
    (home / "capsules/private.opcapsule").write_bytes(shared.read_bytes())
    (home / "capsules/wrong.opgraph").write_text(doc)
    (workspace_root(admin) / "graphs/admin.opgraph").write_text(doc)
    for i, file in enumerate((folder / "hello.opgraph", folder / "sub", folder / "missing.opgraph")):
        os.utime(file, (1735689600 + i, 1735689600 + i))
    return OPEN


OPEN = r"""
  const q = sel => doc.querySelector(sel), all = sel => [...doc.querySelectorAll(sel)];
  const win = doc.defaultView;
  const select = path => '[data-personal-path="' + path + '"]';
  const graphs = '#capsule-graph-files', capsules = '#capsule-files';
  const files = box => all(box + ' [data-personal-path]').map(b => b.dataset.personalPath);
  const click = (box,path) => q(box + ' ' + select(path)).click();
  await logout();
  await login('Bob', 'canvas');
  await wait('first tab', () => q('#canvas-tab-list [aria-selected=true]'));
  const original = q('#canvas-tab-list [aria-selected=true]').dataset.canvasId;
  q('#canvas-name').value = 'existing draft';
  q('#canvas-name').dispatchEvent(new win.Event('input'));
  const calls = [], send = win.fetch.bind(win);
  win.fetch = async (url, options) => {
    if (url === '/api/execute') calls.push(JSON.parse(options.body).command);
    return send(url,options);
  };
  await workspacePage('capsules');
  await wait('uploaded files without history', () => files(graphs).length === 3 && files(capsules).length === 1);
  check(files(graphs).join('|') === '~/graphs/missing.opgraph|~/graphs/sub|~/graphs/hello.opgraph', 'newest first');
  check(files(capsules)[0] === '~/capsules/private.opcapsule' && !q('#capsule-rows [data-capsule]'), 'personal only');
  check(!calls.some(name => /import-|inspect-capsule|analysis.submit/.test(name)), 'no implicit import');
  check(q(graphs + ' time').dateTime === '2025-01-01T00:00:02.000Z', 'time field');
  q(graphs + ' [data-order]').click();
  await wait('oldest first', () => files(graphs)[0] === '~/graphs/hello.opgraph');
  click(graphs,'~/graphs/sub');
  await wait('nested', () => files(graphs)[0] === '~/graphs/sub/hello.opgraph');
  q(graphs + ' [data-parent]').click();
  await wait('back', () => files(graphs).length === 3);
  check(q(graphs + ' [data-parent]').hidden, 'stop at graphs');
  click(graphs,'~/graphs/missing.opgraph');
  await wait('missing operator', () => q(graphs + ' [role=status].error'));
  check(q(graphs).textContent.includes('99.0.0') && q('#page-canvas').hidden, 'reject whole graph');
  click(graphs,'~/graphs/hello.opgraph');
  await wait('graph draft', () => !q('#page-canvas').hidden && q('#canvas-graph-id').value === 'personal_test'
    && q('.workflow-node') && !q('#page-canvas').inert);
  check(all('#canvas-tab-list [role=tab]').length === 2 && q('#canvas-build').disabled, 'unbound new tab');
  q('#canvas-tab-list [data-canvas-id="' + original + '"]').click();
  await wait('other draft unchanged', () => q('#canvas-name').value === 'existing draft');
  q('#canvas-open').click();
  await wait('canvas graph directory', () => files('#canvas-graph-files').length === 3);
  q('#canvas-saved-pool').hidePopover();
  q('#canvas-open-capsule').click();
  await wait('canvas capsule directory', () => files('#canvas-capsule-files').length === 1);
  q('#canvas-close-review').click();
  await workspacePage('capsules');
  await wait('capsule row', () => files(capsules).length === 1 && !q(capsules).inert);
  click(capsules,'~/capsules/private.opcapsule');
  await wait('verify only', () => q('#canvas-import-plan') && !q('#canvas-import-plan').disabled);
  check(!calls.includes('analysis.import-capsule') && !q('#canvas-confirm-submit'), 'not yet imported');
  q('#canvas-import-plan').click();
  await wait('imported', () => q('#canvas-confirm-submit') && !q('#canvas-confirm-submit').disabled);
  q('#canvas-close-review').click();
  await workspacePage('capsules');
  await wait('both file and import record', () => files(capsules).length === 1 && q('#capsule-rows [data-capsule]'));
  check(!calls.some(name => ['analysis.save','analysis.submit','analysis.run'].includes(name)), 'no implicit work');
  await logout();
  check(!q('[data-personal-path]'), 'files cleared');
  await login('Owner', 'canvas');
  await workspacePage('capsules');
  await wait('different workspace', () => files(graphs)[0] === '~/graphs/admin.opgraph' && !q(capsules).inert);
  check(!files(capsules).length && files(graphs).length === 1, 'no shared or other account files');
  await observe({success:true});
"""


@pytest.mark.parametrize("live_studio", [prepare], indirect=True, ids=["personal-files"])
def test_personal_graph_and_capsule_files_are_not_history(live_studio):
    observations, _, accounts, _ = live_studio
    result = observations.get(timeout=55)
    assert result == {"success": True}, result
    bob = analysis.Workspace(accounts.data_root, accounts.list(only="bob")[0], root=accounts.data_root.parent)
    listing = bob.list()
    assert not listing["graphs"]
    assert len(listing["capsules"]) == 1 and not listing["capsules"][0]["runs"]


def late_open(kind):
    def scenario(request):
        prepare(request)
        return f"const kind = {json.dumps(kind)};" + r"""
  const win = doc.defaultView, q = selector => doc.querySelector(selector);
  const selected = () => q('#canvas-tab-list [aria-selected=true]')?.dataset.canvasId;
  const ready = () => selected() && !q('#page-canvas').inert && !q('#page-canvas').hidden;
  await logout();
  await login('Bob', 'canvas');
  await wait('initial canvas', ready);
  const tab = selected();
  const editTitle = value => {
    q('#canvas-name').value = value;
    q('#canvas-name').dispatchEvent(new win.Event('input'));
  };
  editTitle('existing draft');
  await workspacePage('capsules');
  const file = kind === 'graph' ? '~/graphs/hello.opgraph' : '~/capsules/private.opcapsule';
  const button = () => q('[data-personal-path="' + file + '"]');
  await wait('file', () => button() && !button().closest('[inert]'));
  const send = win.fetch.bind(win), calls = [];
  let release, returned = false;
  win.fetch = async (url, options) => {
    const cmd = url === '/api/execute' && JSON.parse(options.body).command;
    if (cmd) calls.push(cmd);
    const response = await send(url, options);
    if (cmd === 'analysis.discover' && !release) {
      await response.clone().json();
      await new Promise(done => { release = done; });
      returned = true;
    }
    return response;
  };
  button().click();
  await wait('first visit loading', () => release && q('#page-canvas').inert && !q('#page-canvas').hidden);
  await workspacePage('preferences');
  await workspacePage('canvas');
  await wait('new visit', ready);
  editTitle('new draft');
  release();
  await wait('old visit returned', () => returned && !button()?.closest('[inert]'));
  check(selected() === tab && q('#canvas-name').value === 'new draft', 'retain the current draft');
  check(doc.querySelectorAll('#canvas-tab-list [role=tab]').length === 1, 'no new tab');
  check(!q('#canvas-review-dialog').open, 'no late review');
  check(!calls.some(cmd => ['analysis.import-capsule','analysis.save','analysis.submit'].includes(cmd)), 'no writes');
  await observe({success:true});
"""
    return scenario


@pytest.mark.parametrize("live_studio", [late_open(k) for k in ("graph", "capsule")],
                         indirect=True, ids=["graph", "capsule"])
def test_changed_visit_drops_old_file_open(live_studio):
    assert live_studio[0].get(timeout=50) == {"success": True}
