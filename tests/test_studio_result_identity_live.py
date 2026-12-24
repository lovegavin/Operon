"""Studio identities for docs/protocol/{graph,capsule-run}.md."""

import json

import pytest

from operon.analysis import Workspace
from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_named_outputs_live import named_run


IDENTITY = r"""
  const language = locale => {
    const picker = doc.querySelector('#lang');
    picker.value = locale;
    picker.dispatchEvent(new Event('change', {bubbles:true}));
  };
  const ids = () => ['revision','capsule','run'].map(key => field('result-' + key).textContent);
  const cleared = () => field('steps').hidden && ids().every(v => !v);
  const identity = () => {
    const info = field('result-identity');
    check(info && info.getClientRects().length && field('step-detail').hidden, 'verified result identity before steps');
    const prior = ids();
    for (const [locale, labels] of [['en', ['Result revision','Capsule ID','Run ID']], ['zh', ['结果修订','胶囊号','运行号']]]) {
      language(locale);
      check([...info.querySelectorAll('dt')].map(n => n.innerText).join('|') === labels.join('|') &&
            ids().every((v,i) => v && v === prior[i]), 'local identity labels ' + locale);
    }
    return prior;
  };
"""


GROUPED = IDENTITY + r"""
  const csv = '大区,预算,实收\n东,4,40\n东,8,80\n';
  input('csv',csv); input('group','大区'); input('value','预算');
  const original = await save();
  input('value','实收');
  const latest = await save();
  const choose = revision => {
    field('saved').value = revision;
    field('saved').dispatchEvent(new Event('change', {bubbles:true}));
  };
  choose(original);
  check(field('build').disabled && !field('open').disabled, 'open selected revision before build');
  for (const [locale, label] of [['en','Open graph'],['zh','打开图']]) {
    language(locale);
    check(field('open-hint').innerText.includes(label) && !field('open-hint').hidden &&
          field('csv').value === csv && field('value').value === '实收' &&
          field('revision').textContent === latest, 'selection keeps editor ' + locale);
  }
  choose(latest);
  check(!field('build').disabled && field('open-hint').hidden, 'return to open revision');
  choose(original);
  await click('open');
  check(!field('build').disabled && field('open-hint').hidden && field('value').value === '预算' &&
        field('csv').value === csv, 'opened original');
  await click('build');
  await click('run');
  const first = await result(), expected = [original, first.capsule, first.run];
  const matches = values => values.every((v,i) => v === expected[i]);
  check(matches(identity()) && first.rows[0][2] === '12', 'executed original');
  choose(latest);
  await click('open');
  check(cleared(), 'graph switch');
  input('capsule',first.capsule); input('run-id',first.run);
  await click('lookup');
  check(matches(identity()) && field('revision').textContent === latest &&
        field('value').value === '实收', 'lookup independent of open revision');
  input('value','预算');
  await click('find');
  field('matches').value = first.run;
  field('matches').dispatchEvent(new Event('change', {bubbles:true}));
  await click('lookup');
  check(matches(identity()) && field('revision').textContent === '—', 'history without opening graph');
  await click('load-steps');
  await wait('actual steps', () => !field('load-steps').disabled && !field('step-detail').hidden);
  check(matches(ids()), 'expanded identity');
  await click('load-steps');
  check(matches(identity()), 'collapsed identity');
  input('run-id','');
  check(cleared(), 'clear run');
  await observe({original, latest, expected});
"""


@pytest.mark.parametrize('live_studio', [GROUPED], indirect=True, ids=['grouped'])
def test_selected_revision_must_be_open_and_result_keeps_its_own_revision(live_studio, record_property):
    observations, _, accounts, _ = live_studio
    seen = observations.get(timeout=40)
    assert 'expected' in seen, seen
    user = Workspace(accounts.data_root, accounts.list(only='alice')[0])
    revision, capsule, run = seen['expected']
    record = user.result(capsule, run)
    assert revision == record['revision'] == seen['original'] != seen['latest']
    assert record['result']['groups'][0]['sum'] == 12
    assert user.list()['capsules'] == [{'revision': revision, 'capsule_id': capsule, 'runs': [run]}]
    record_property('grouped_identity', json.dumps(seen))


NAMED = IDENTITY + r"""
  await observe({lease:'ready'});
  await click('refresh');
  input('capsule',options('capsules')[0]);
  input('run-id',options('runs')[0]);
  await click('lookup');
  check(!field('named').hidden && field('result').hidden, 'named result');
  const shown = identity();
  input('capsule','');
  check(cleared(), 'clear capsule');
  input('capsule',shown[1]); input('run-id',shown[2]);
  await click('lookup');
  check(identity().every((v,i) => v === shown[i]), 'named lookup');
  await logout();
  check(cleared(), 'clear account');
  await observe({shown});
"""


@pytest.mark.parametrize('live_studio', [NAMED], indirect=True, ids=['named'])
def test_named_result_identity_tracks_verified_export_and_clears_on_logout(named_run, record_property):
    observations, _, _, record, _ = named_run
    seen = observations.get(timeout=40)
    assert seen == {'shown': [record[k] for k in ('revision', 'capsule_id', 'run_id')]}
    record_property('named_identity', json.dumps(seen))
