"""Verify Studio command descriptions with the actual role-filtered command catalog."""

import json

import pytest

from test_studio_analysis_live import live_studio, studio_chrome


CATALOG = r"""
  const el = id => doc.getElementById(id);
  const list = () => Array.from(el('command-list').querySelectorAll('li[data-id]'));
  const filter = value => {
    el('command-filter').value = value;
    el('command-filter').dispatchEvent(new Event('input', {bubbles:true}));
    return list().map(row => row.dataset.id);
  };
  const labels = {};
  for (const actor of ['alice', 'owner']) {
    if (actor === 'owner') {
      doc.querySelector('a[href="#/analysis"]').click();
      await wait('analysis', () => !el('page-analysis').hidden);
      await logout();
      await login('Owner');
    }
    doc.querySelector('a[href="#/commands"]').click();
    await wait('commands', () => !el('page-commands').hidden && list().length);
    labels[actor] = {};
    for (const language of ['zh', 'en']) {
      el('lang').value = language;
      el('lang').dispatchEvent(new Event('change', {bubbles:true}));
      const ids = list().map(row => row.dataset.id);
      const titles = {};
      for (const row of list()) {
        const id = row.dataset.id;
        if (!/^(analysis\.|root\.targets$|graph\.|capsule\.|run\.)/.test(id)) continue;
        row.click();
        check(row.querySelector('.id').textContent === id && !el('command-form').hidden, id);
        titles[id] = [row.querySelector('.muted').textContent, el('command-title').textContent];
      }
      const history = filter(language === 'zh' ? '历史' : 'historical');
      const checked = filter(language === 'zh' ? '远端' : 'remote');
      const original = filter('verify the frozen plan locally');
      filter('');
      labels[actor][language] = {ids, titles, history, checked, original};
    }
  }
  await logout();
  await observe({labels});
"""


@pytest.mark.parametrize("live_studio", [CATALOG], indirect=True, ids=["commands"])
def test_studio_command_labels_and_history(live_studio, record_property):
    observations, _, _, _ = live_studio
    report = observations.get(timeout=40)
    assert "labels" in report, report
    record_property("studio_commands", json.dumps(report, ensure_ascii=False))
    historical = {"graph.list": "analysis.list", "graph.show": "analysis.show", "capsule.list": "analysis.list",
                  "run.status": "analysis.status", "run.journal": "analysis.result"}
    hidden = {"analysis.delegate", "analysis.collect", "analysis.cancel-remote", "analysis.request-assets",
              "analysis.asset-requests", "analysis.save-asset-request"}
    for actor, pair in report["labels"].items():
        assert pair["zh"]["ids"] == pair["en"]["ids"]
        assert set(pair["zh"]["titles"]) == set(pair["en"]["titles"])
        for language, view in pair.items():
            zh = language == "zh"
            titles = view["titles"]
            assert not hidden.intersection(view["ids"])
            assert not any(name.startswith("workspace.") for name in view["ids"])
            assert ("analysis.link" in titles) == ("analysis.stage-file" in titles) == (actor == "owner")
            for name, (summary, title) in titles.items():
                assert name in title and summary in title
                assert any("\u4e00" <= c <= "\u9fff" for c in summary) == zh
                assert not summary.startswith("analysis：")
            for old, current in historical.items():
                summary = titles[old][0]
                assert old in view["history"] and current in summary
                assert ("只读" if zh else "read-only") in summary.lower()
            assert "analysis.review" in view["checked"] and "analysis.review" in view["original"]
            assert ("额度" if zh else "quota") in titles["analysis.review"][0]
            assert ("保存" if zh else "saved") in titles["root.targets"][0]
