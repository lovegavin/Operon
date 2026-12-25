"""Operator choices, saved bindings and build limits per docs/protocol/graph.md."""

import json

import pytest

from operon import analysis
from operon.capsules import frozen
from operon.libraries import build_library_wheel, install_library, uninstall_library
from test_fixed_library_package import make_package
from test_library_graph_binding import ws, _install
from test_studio_analysis_live import live_studio, studio_chrome


@pytest.fixture
def releases(ws):
    for release, impl, title in [("2.0.0", "1.2.0", "按商品计数"), ("3.0.0", "1.3.0", "按地区计数")]:
        folder, manifest = make_package(ws.data.parent, version=release)
        manifest["operators"][0].update(version=impl, title=title)
        if impl == "1.3.0":
            files = folder / "operators"
            (files / "count.py").write_bytes(
                b'from .helper import count\r\ndef run(inputs, params):\r\n    return {"rows": count(inputs["csv"])}\r\n')
            (files / "helper.py").write_bytes(b"def count(text): return len(text.splitlines())\n")
            (files / "unused.py").write_bytes(b"# not required by this revision\n")
        (folder / "library.json").write_text(json.dumps(manifest), encoding="utf-8")
        install_library(ws.data, build_library_wheel(folder))
    return ws


def test_version_titles_and_exact_search_keep_metadata_separate(releases):
    found = analysis.discover(data=releases.data)
    names = found["descriptions_by_version"]["prices.count"]
    assert set(names) == {"1.2.0", "1.3.0"}
    for version, title in [("1.2.0", "按商品计数"), ("1.3.0", "按地区计数")]:
        selected = analysis.discover(query=title, data=releases.data)
        exact = analysis.discover(name="prices.count", version=version, data=releases.data)
        assert names[version]["zh"] == names[version]["en"] == title
        assert exact == selected
        assert exact["descriptions"]["prices.count"] == names[version]
        operator, = exact["operators"]
        assert operator["version"] == version and "title" not in operator and "source" not in operator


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
  const operator = v => q('#operator-list [data-operator="prices.count"][data-version="'+v+'"]');
  const button = v => q('#canvas-palette [data-operator="prices.count"][data-library="'+v+'"]');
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
  await wait('two versions', () => operator('1.2.0') && operator('1.3.0'));
  const title = '按地区计数';
  check(operator('1.2.0').innerText.includes('按商品计数') && operator('1.3.0').innerText.includes(title), 'titles');
  check(operator('1.3.0').innerText.includes('未获准运行'), 'capability');
  change('#operator-search', '地区计数');
  check(!operator('1.2.0') && operator('1.3.0'), 'filter by exact title');
  operator('1.3.0').click();
  await wait('metadata', () => q('#operator-detail .operator-raw-json'));
  const details = q('#operator-detail');
  check(details.innerText.includes(title) && details.innerText.includes('未获准运行'), 'detail');
  lang('en');
  check(details.innerText.includes('Execution unavailable'), 'translated detail');
  await go('canvas');
  await wait('palette', () => button('1.3.0'));
  check(button('1.3.0').title.includes(title) && button('1.3.0').innerText.includes('Execution unavailable'), 'palette title');
  change('#canvas-search', title);
  check(!button('1.2.0') && button('1.3.0'), 'palette filter');
  q('#canvas-palette [data-add-input]').click();
  change('[data-input-text]', 'id,price\npersonal-rows-51,42\n');
  button('1.3.0').click();
  await wait('inspector', () => q('[data-param="limit"]'));
  check(q('#canvas-inspector').innerText.includes('Execution unavailable'), 'inspector');
  change('[data-connection="csv"]','input.csv1','change');
  change('[data-param="limit"]','9');
  change('[data-final="rows"]','items');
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
  await go('analysis');
  await wait('open frozen plan', () => !q('#page-analysis').hidden && options('capsules').includes(capsule));
  input('capsule', capsule);
  check(field('run').disabled && field('queue').disabled && field('capsule-files').disabled &&
        field('status').innerText.includes('未获准运行'), 'review only');
  field('library').open = true;
  const choices = [...field('operator').options];
  const index = choices.findIndex(o => o.text.includes('prices.count') && o.text.includes('1.3.0'));
  check(index >= 0, 'exact version option');
  field('operator').selectedIndex = index;
  field('operator').dispatchEvent(new win.Event('change', {bubbles:true}));
  check(field('description').innerText.includes(title), 'exact version title in analysis ' + index + ' ' + field('description').textContent + ' ' + field('operator').selectedIndex);
  await click('preview');
  check(field('scope').innerText.includes('未获准运行') && field('scope').innerText.includes('1.3.0'), 'preview');
  field('run').click();
  field('queue').click();
  await go('capsules');
  const choice = () => q('[data-capsule-graph-choice="'+revision+'"]');
  await wait('saved revision', choice);
  choice().click();
  await wait('warning before input', () => q('[data-capsule-input]') &&
    q('#capsule-binding').innerText.includes('未获准运行'));
  lang('en');
  check(q('#capsule-binding').innerText.includes('Execution unavailable'), 'translated limitation');
  change('[data-capsule-input]', 'id,price\npersonal-rows-51,42\n');
  check(!q('#build-capsule').disabled, 'can build from saved revision');
  q('#build-capsule').click();
  await wait('same plan', () => q('#run-capsule').value === capsule && !q('#build-capsule').disabled);
  check(q('#run-capsule-start').disabled && q('#run-hint').innerText.includes('Execution unavailable'), 'run blocked');
  q('[data-capsule="'+capsule+'"]').click();
  await wait('plan approved for inspection only', () => q('#capsule-detail').innerText.includes('Execution unavailable'));
  check(q('#capsule-detail').innerText.includes('prices.count') && rawBuilds === 2, 'two explicit builds');
  await observe({revision, capsule, saved, commands, leak});
  await go('analysis');
  await wait('after uninstall', () => !q('#page-analysis').hidden &&
    ![...field('operator').options].some(o => o.text.includes('prices.count')));
  check(options('capsules').includes(capsule) && field('run').disabled && field('queue').disabled, 'still blocked');
  await click('preview');
  check(field('scope').innerText.includes('Execution unavailable'), 'frozen decision survives removal');
  await go('capsules');
  await wait('reselect after removal', choice);
  choice().click();
  await wait('missing', () => q('#capsule-binding').innerText.includes('missing'));
  check(q('#build-capsule').disabled && q('[data-capsule-input]').value.includes('personal-rows-51'),
    'missing implementation blocks a new build and preserves edits');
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
    assert graph["nodes"][0]["operator"] == {"name": "prices.count", "version": "1.3.0"}
    assert graph["nodes"][0]["params"] == {"limit": 9} and graph["outputs"] == {"items": "n1.rows"}
    assert result["commands"].count("analysis.build") == 2
    alice, = accounts.list(only="alice")
    current = analysis.Workspace(releases.data, alice)
    assert current.show(result["revision"])["graph"] == graph
    plan = current.capsules / result["capsule"] / "plan.json"
    before = plan.read_bytes()
    for release in ("2.0.0", "3.0.0"):
        uninstall_library(releases.data, "prices", release)
    resume.set()
    done = observations.get(timeout=55)
    assert done.get("tables") == 4 and not done["leak"], done
    assert not {"analysis.run", "analysis.submit", "analysis.group"} & set(done["commands"])
    assert current.list()["capsules"] == [{"capsule_id": result["capsule"], "revision": result["revision"],
                                         "run_supported": False, "runs": []}]
    assert plan.read_bytes() == before and not (plan.parent / "runs").exists()
    document = json.loads(before)
    _, _, catalog = frozen.verify(document)
    source = catalog["prices.count", "1.3.0"][1]
    assert set(source.files) == {"operators/count.py", "operators/helper.py"}
    assert source.files["operators/helper.py"] == "def count(text): return len(text.splitlines())\n"
    result["source_digests"] = {p: h for p, h in document["manifest"].items() if p.endswith(".py")}
    assert len(result["source_digests"]) == 2
    record_property("authored", json.dumps(result))


@pytest.fixture
def conflict(ws):
    _install(ws)
    _install(ws, "3.0.0", changed="source")
    return ws


CONFLICT = HEAD + r"""
  await go('operators');
  await wait('operator catalog', () => q('#operator-list [data-operator="prices.length"]'));
  const status = q('#operator-status');
  check(!operator('1.2.0') && status.innerText.includes('冲突') && status.innerText.includes('prices.count'), 'conflict');
  lang('en');
  check(status.innerText.includes('conflict') && status.innerText.includes('1.2.0'), 'version');
  await go('canvas');
  await wait('palette', () => q('#canvas-palette [data-operator="prices.length"]'));
  const list = q('#canvas-palette');
  check(!button('1.2.0') && list.innerText.includes('conflict') && list.innerText.includes('prices.count'), 'not selectable');
  await logout();
  check(!list.textContent && !q('#canvas-binding').textContent && !status.textContent, 'logout');
  await observe({commands, leak});
"""


@pytest.mark.parametrize("live_studio", [CONFLICT], indirect=True, ids=["conflicting-definition"])
def test_studio_does_not_offer_conflicting_implementations(conflict, live_studio):
    result = live_studio[0].get(timeout=50)
    assert result.get("leak") is False and "analysis.save" not in result["commands"], result
