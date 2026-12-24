"""Studio inspection of frozen references per docs/protocol/asset-plan.md."""

import json

import pytest

from operon.assets import plan
from test_capsule_versioned_assets import COUNT, NEW, OLD, _frozen_versions
from test_studio_analysis_live import live_studio, studio_chrome


INSPECT = r"""
  await observe({probe:true});
  const q = selector => doc.querySelector(selector);
  const el = name => doc.getElementById('asset-' + name);
  q('#nav a[href="#/assets"]').click();
  await wait('my frozen graph', () => el('plan-capsule').value && !el('resolve-capsule').disabled &&
     el('saved-count').textContent.includes('0 '));
  el('resolve-capsule').click();
  const rows = () => [...doc.querySelectorAll('.asset-dep-row')];
  await wait('read frozen assets', () => !el('resolve-capsule').disabled && rows().length === 3);
  check(el('plan-run').disabled && !el('plan-editor').hidden, 'ordinary account');
  const query = el('dep-filter'), version = el('dep-version-filter');
  query.value = 'sample-sales.count';
  query.dispatchEvent(new Event('input', {bubbles:true}));
  check(rows().length === 2, 'two distinct versions');
  const seen = [];
  for (const value of ['1.2.0','1.3.0']) {
    const option = [...version.options].find(item => item.value.endsWith(value));
    check(option && !option.text.includes('tables'), 'capsule should not be attributed to tables');
    version.value = option.value;
    version.dispatchEvent(new Event('change', {bubbles:true}));
    check(rows().length === 1 && el('dep-editor').hidden, 'filter resets stale references');
    const row = rows()[0];
    row.querySelector('[data-asset-dep-view]').click();
    const title = el('dep-editor-title').textContent;
    check(title.includes(value) && !title.includes('tables'), 'frozen implementation version');
    seen.push({name:row.querySelector('.asset-dep-id').textContent, version:value,
               references:[...el('dep-editor-selector').querySelectorAll('li')].map(item => item.textContent)});
  }
  version.value = '';
  version.dispatchEvent(new Event('change', {bubbles:true}));
  query.value = 'sample-sales.count@1.2.0';
  query.dispatchEvent(new Event('input', {bubbles:true}));
  check(rows().length === 1 && rows()[0].innerText.includes('1.2.0'), 'exact implementation key');
  await observe({seen, capsule:el('plan-capsule').value});
"""


@pytest.mark.parametrize("live_studio", [INSPECT], indirect=True, ids=["frozen-implementations"])
def test_studio_filters_each_implementation_with_its_own_assets(live_studio, tmp_path, record_property):
    observations, resume, accounts, _ = live_studio
    assert observations.get(timeout=40) == {"probe": True}
    alice, = accounts.list(only="alice")
    ws, capsule = _frozen_versions(tmp_path, alice)
    resume.set()
    observed = observations.get(timeout=45)
    assert observed.get("capsule") == capsule, observed
    document, = plan.list_plans(ws.data)
    assert observed["seen"] == [{"name": COUNT, "version": document["source"]["implementations"][key],
                                 "references": document["operators"][key]} for key in (OLD, NEW)]
    record_property("studio_frozen_versions", json.dumps(observed))
