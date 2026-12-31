"""Operator choices, saved bindings and build limits per docs/protocol/graph.md."""

import json

import pytest

from operonsi import analysis
from operonsi.capsules import frozen
from operonsi.libraries import LibraryError, build_library_wheel, install_library, uninstall_library
from library_fixtures import counter_entry, counting_wheel
from test_fixed_library_package import make_package
from test_library_graph_binding import ws
from test_studio_analysis_live import live_studio, studio_chrome


@pytest.fixture
def releases(ws):
    for library, release, title in [("prices", "2.0.0", "按商品计数"), ("prices", "3.0.0", "按地区计数"),
                                    ("orders", "3.0.0", "按订单计数")]:
        folder, manifest = make_package(ws.data.parent, library=library, version=release)
        manifest["operators"][0].update(id="prices.count", title=title)
        if library == "prices" and release == "3.0.0":
            files = folder / "operators"
            (files / "count.py").write_bytes(
                counter_entry("from .helper import count", 'count(inputs["csv"])', newline="\r\n"))
            (files / "helper.py").write_bytes(b"def count(text): return len(text.splitlines())\n")
            (files / "unused.py").write_bytes(b"# not required by this revision\n")
        (folder / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
        install_library(ws.data, counting_wheel(folder))
    return ws


def test_version_titles_and_exact_search_keep_metadata_separate(releases):
    found = analysis.discover(data=releases.data)
    names = {(item["library_id"], item["library_version"]): item for item in found["operator_descriptions"]
             if item["operator_id"] == "prices.count"}
    assert set(names) == {("prices", "2.0.0"), ("prices", "3.0.0"), ("orders", "3.0.0")}
    for (library, version), title in [(("prices", "2.0.0"), "按商品计数"), (("prices", "3.0.0"), "按地区计数"),
                                      (("orders", "3.0.0"), "按订单计数")]:
        selected = analysis.discover(query=title, data=releases.data)
        ref = dict(library_id=library, library_version=version, operator_id="prices.count")
        exact = analysis.discover(**ref, data=releases.data)
        assert names[library, version] == {**ref, "zh": title, "en": title,
                                            "form_counts": {"inputs": 0, "outputs": 1}}
        assert exact == selected
        assert exact["operator_descriptions"] == [names[library, version]]
        operator, = exact["operators"]
        assert ref.items() <= operator.items() and not {"name", "version", "title", "source"} & operator.keys()


HEAD = r"""/* canvas */
  const q = selector => doc.querySelector(selector), win = doc.defaultView;
  const change = (selector, value, event = 'input') => {
    const el = q(selector);
    check(el && !el.matches(':disabled'), selector);
    el.value = value;
    check(el.value === value, selector + ' ' + value);
    el.dispatchEvent(new win.Event(event, {bubbles:true}));
  };
  const go = async page => {
    if (page === 'analysis') win.location.hash = '#/analysis';
    else await workspacePage(page);
  };
  const lang = code => change('#lang', code, 'change');
  const selector = (v, lib) => '[data-operator="prices.count"][data-library="'+lib+'"][data-version="'+v+'"]';
  const operator = (v, lib = 'prices') => q('#operator-list ' + selector(v, lib));
  const button = (v, lib = 'prices') => q('#canvas-palette ' + selector(v, lib));
  const send = win.fetch.bind(win), commands = [], saved = [];
  let leak = false, rawBuilds = 0;
  win.fetch = async (url, options) => {
    if (String(options?.body).includes('personal-rows-51')) {
      if (url === '/api/execute' && JSON.parse(options.body).command === 'analysis.build') rawBuilds++;
      else leak = true;
    }
    if (url === '/api/execute') {
      const request = JSON.parse(options.body);
      commands.push(request.command);
      if (request.command === 'analysis.save') saved.push(JSON.parse(request.args.graph));
    }
    return send(url, options);
  };
  lang('zh');
"""


CHOICE = HEAD + r"""
  {
  await go('operators');
  await wait('two versions', () => operator('2.0.0') && operator('3.0.0'));
  const title = '按地区计数';
  check(operator('3.0.0','orders')?.innerText.includes('按订单计数'), 'same operator ID in another library');
  check(operator('2.0.0').innerText.includes('按商品计数') && operator('3.0.0').innerText.includes(title), 'titles');
  check(operator('3.0.0').innerText.includes('未获准运行'), 'capability');
  const group = name => q('#operator-sources [data-source="' + name + '"]');
  check(group('build').innerText.includes('仅打包 6') && group('reader').innerText.includes('0') && !group('aggregate') && !group('installed') &&
    group('compute').innerText.includes('0') && group('writer').innerText.includes('2'), 'separate execution limits');
  group('compute').click();
  check(!operator('3.0.0') && !operator('2.0.0'), 'build-only declarations excluded from running counts');
  group('build').click();
  check(operator('3.0.0') && operator('2.0.0') && operator('3.0.0','orders'), 'select all build-only releases');
  group('build').click();
  check(!q('#operator-sources [aria-pressed=true]'), 'clear active filter');
  change('#operator-search', '地区计数');
  check(!operator('2.0.0') && operator('3.0.0') && !operator('3.0.0','orders'), 'filter by exact title');
  operator('3.0.0').click();
  await wait('metadata', () => q('#operator-detail .operator-raw-json'));
  const details = q('#operator-detail');
  check(details.innerText.includes(title) && details.innerText.includes('未获准运行'), 'detail');
  lang('en');
  check(details.innerText.includes('Execution unavailable'), 'translated detail');
  await go('canvas');
  await wait('palette', () => button('3.0.0'));
  check(button('3.0.0').title.includes(title) && button('3.0.0').innerText.includes('Execution unavailable'), 'palette title');
  check(button('3.0.0','orders')?.title.includes('按订单计数'), 'palette library');
  change('#canvas-search', title);
  check(!button('2.0.0') && button('3.0.0'), 'palette filter');
  button('3.0.0').click();
  q('#canvas-inspector [data-reader-text]').click();
  change('[data-input-text]', 'id,price\npersonal-rows-51,42\n');
  q('.workflow-node[data-node="n1"]').click();
  await wait('inspector', () => q('[data-param="limit"]'));
  check(q('#canvas-inspector').innerText.includes('Execution unavailable'), 'inspector');
  change('[data-connection="csv"]','input.source1','change');
  change('[data-param="limit"]','9');
  check(!q('[data-final="rows"]'), 'build-only reader cannot declare a Form file');
  const save = q('#canvas-save'), build = q('#canvas-build');
  check(!save.disabled, 'authoring stays available');
  save.click();
  await wait('saved', () => !save.disabled && q('#canvas-revision').textContent.length === 64);
  const revision = q('#canvas-revision').textContent;
  const note = q('#canvas-binding');
  check(!build.disabled && !note.hidden && note.innerText.includes('Execution unavailable'), 'can build');
  check(!leak && !rawBuilds, 'raw input is local until explicit build');
  lang('zh');
  check(!build.disabled && note.innerText.includes('未获准运行'), 'build warning');
  build.click();
  const preview = q('#canvas-review-dialog');
  await wait('frozen on canvas', () => preview.open && preview.dataset.view === 'preview' &&
    !q('#page-canvas').inert && q('#canvas-confirm-submit')?.getClientRects().length);
  const capsule = q('#canvas-result').textContent;
  check(/^cap_[a-f0-9]{64}$/.test(capsule) && rawBuilds === 1 && preview.innerText.includes(capsule) &&
    preview.innerText.includes(revision), 'explicit build');
  check(q('#canvas-target').value === 'local' && q('#canvas-confirm-submit').disabled &&
    q('#canvas-review-note').innerText.includes('未获准运行'),
    'unapproved operator: local submission must be disabled in canvas preview');
  q('#canvas-close-review').click();
  check(!preview.open && !q('#canvas-receipt').dataset.run, 'no implicit run');
  await go('capsules');
  const review = () => q('[data-capsule-open="'+capsule+'"]');
  await wait('review frozen plan', review);
  review().click();
  await wait('frozen canvas preview', () => preview.open && preview.innerText.includes(capsule) &&
    q('#canvas-confirm-submit')?.disabled && q('#canvas-review-note').innerText.includes('未获准运行'));
  check(preview.textContent.includes('prices.count') && preview.textContent.includes('3.0.0'), 'exact version');
  q('#canvas-confirm-submit').click();
  check(!q('#canvas-receipt').dataset.run, 'disabled submit cannot run');
  q('#canvas-close-review').click();
  await go('capsules');
  const choice = () => q('[data-capsule-graph-choice="'+revision+'"]');
  await wait('saved revision', choice);
  choice().click();
  await wait('warning before input', () => q('#capsule-inputs code') &&
    q('#capsule-binding').innerText.includes('未获准运行'));
  lang('en');
  check(q('#capsule-binding').innerText.includes('Execution unavailable'), 'translated limitation');
  check(q('#build-capsule').disabled && q('#capsule-local-inputs').disabled &&
    !q('#capsule-inputs').querySelector('input,button,textarea'), 'unsaved text cannot be reused by the capsule page');
  q('[data-capsule="'+capsule+'"]').click();
  await wait('plan approved for inspection only', () => q('#capsule-detail').innerText.includes('Execution unavailable'));
  check(q('#capsule-detail').innerText.includes('prices.count') && rawBuilds === 1, 'only the bound canvas built');
  await observe({revision, capsule, saved, commands, leak});
  await go('operators');
  await wait('after uninstall', () => q('#operator-sources [data-source="reader"]') &&
    !q('#operator-list [data-operator="prices.count"]'));
  await go('capsules');
  await wait('review after removal', review);
  review().click();
  await wait('frozen decision survives removal', () => preview.open && preview.innerText.includes(capsule) &&
    q('#canvas-confirm-submit')?.disabled && q('#canvas-review-note').innerText.includes('Execution unavailable'));
  q('#canvas-close-review').click();
  await go('capsules');
  await wait('reselect after removal', choice);
  choice().click();
  await wait('missing', () => q('#capsule-binding').innerText.includes('missing'));
  check(q('#build-capsule').disabled && !q('#capsule-inputs').innerText.includes('personal-rows-51'),
    'missing implementation blocks a new build without private input text');
  await go('assets');
  await wait('library menu', () => [...q('#asset-plan-library').options].some(o => o.value === 'tables'));
  change('#asset-plan-library', 'tables', 'change');
  const boxes = () => [...doc.querySelectorAll('#asset-operators [data-asset-operator]')];
  await wait('trusted table operators', () => boxes().length === 4);
  check(!q('#asset-operators').innerText.includes('prices.'), 'trusted catalog only');
  await observe({commands, leak, tables:boxes().length});
  }
"""


@pytest.mark.parametrize("live_studio", [CHOICE], indirect=True, ids=["choose-implementation"])
def test_exact_implementation_can_be_saved_and_frozen_without_authorizing_execution(releases, live_studio, record_property):
    observations, resume, accounts, _ = live_studio
    result = observations.get(timeout=65)
    assert "revision" in result and not result["leak"], result
    graph, = result["saved"]
    assert graph["nodes"][0]["operator"] == {"library_id": "prices", "library_version": "3.0.0",
                                               "operator_id": "prices.count"}
    assert graph["nodes"][0]["params"] == {"limit": 9} and graph["outputs"] == {}
    assert result["commands"].count("analysis.build") == 1
    alice, = accounts.list(only="alice")
    current = analysis.Workspace(releases.data, alice)
    assert current.show(result["revision"])["graph"] == graph
    plan = current.capsules / result["capsule"] / "plan.json"
    before = plan.read_bytes()
    for release in ("2.0.0", "3.0.0"):
        uninstall_library(releases.data, "prices", release)
    uninstall_library(releases.data, "orders", "3.0.0")
    resume.set()
    done = observations.get(timeout=55)
    assert done.get("tables") == 4 and not done["leak"], done
    assert not {"analysis.run", "analysis.submit", "analysis.group"} & set(done["commands"])
    assert current.list()["capsules"] == [{"capsule_id": result["capsule"], "revision": result["revision"],
                                         "run_supported": False, "runs": []}]
    assert plan.read_bytes() == before and not (plan.parent / "runs").exists()
    document = json.loads(before)
    _, _, catalog = frozen.verify(document)
    source = catalog["prices", "3.0.0", "prices.count"][1]
    assert set(source.files) == {"operators/count.py", "operators/helper.py"}
    assert source.files["operators/helper.py"] == "def count(text): return len(text.splitlines())\n"
    result["source_digests"] = {p: h for p, h in document["manifest"].items() if p.endswith(".py")}
    assert len(result["source_digests"]) == 2
    record_property("authored", json.dumps(result))


@pytest.fixture
def conflict(ws, monkeypatch, request):
    folder, manifest = make_package(ws.data.parent, library="tables", version=request.param)
    manifest["operators"][0]["id"] = "table.group"
    (folder / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(LibraryError) as refused:
        install_library(ws.data, build_library_wheel(folder))
    assert refused.value.code == "library_manifest_invalid" and refused.value.field == "operators"
    assert not list(ws.data.parent.glob("*.whl"))

    # A conflicting installation predating that guard must still be excluded in Studio.
    available = analysis._available

    def prior_conflict(*args, **kwargs):
        catalog, titles, conflicts = available(*args, **kwargs)
        key = ("tables", request.param, "table.group")
        catalog.pop(key, None)
        return catalog, titles, conflicts | {key}

    monkeypatch.setattr(analysis, "_available", prior_conflict)
    return ws


CONFLICT = HEAD + r"""
  await go('operators');
  await wait('operator catalog', () => q('#operator-list [data-operator="chart.bar"]'));
  const status = q('#operator-status');
  const groups = root => [...q(root).querySelectorAll('[data-library="tables"][data-operator="table.group"]')]
    .map(el => el.dataset.version);
  const available = BLOCKED === CURRENT ? [] : [CURRENT];
  check(JSON.stringify(groups('#operator-list')) === JSON.stringify(available) &&
    status.innerText.includes('冲突') && status.innerText.includes('table.group'), 'conflict');
  lang('en');
  check(status.innerText.includes('conflict') && status.innerText.includes('tables@' + BLOCKED), 'version');
  await go('canvas');
  await wait('palette', () => q('#canvas-palette [data-operator="chart.bar"]'));
  const list = q('#canvas-palette');
  check(JSON.stringify(groups('#canvas-palette')) === JSON.stringify(available) &&
    list.innerText.includes('conflict') && list.innerText.includes('tables@' + BLOCKED) &&
    list.innerText.includes('table.group'), 'only the conflicting release is unavailable');
  const selectable = groups('#canvas-palette');
  await logout();
  check(!list.textContent && !q('#canvas-binding').textContent && !status.textContent, 'logout');
  await observe({commands, leak, selectable});
"""


@pytest.mark.parametrize("conflict,live_studio", [
    (version, CONFLICT.replace("BLOCKED", json.dumps(version)).replace("CURRENT", json.dumps(analysis._TABLE_VERSION)))
    for version in (analysis._TABLE_VERSION, "1.3.0")
], indirect=True, ids=["conflicting-definition", "different-release"])
def test_studio_does_not_offer_conflicting_implementations(conflict, live_studio, record_property):
    result = live_studio[0].get(timeout=50)
    assert result.get("leak") is False and "analysis.save" not in result["commands"], result
    record_property("selectable_table_versions", json.dumps(result["selectable"]))
