"""Studio identities for docs/protocol/{graph,capsule-run}.md."""

import json

import pytest

from operonsi.analysis import Workspace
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
  await click('refresh');
  check(field('saved').value === original && field('revision').textContent === latest &&
        field('build').disabled && !field('open-hint').hidden, 'history refresh keeps pending choice');
  choose(latest);
  check(!field('build').disabled && field('open-hint').hidden, 'return to open revision');
  choose(original);
  const labels = field('saved').textContent;
  await click('open');
  check(field('saved').textContent === labels, 'opening preserves all saved revision labels');
  check(!field('build').disabled && field('open-hint').hidden && field('value').value === '预算' &&
        field('csv').value === csv, 'opened original');
  await click('build');
  choose(latest);
  await click('run');
  const first = await result(), expected = [original, first.capsule, first.run];
  const matches = values => values.every((v,i) => v === expected[i]);
  check(matches(identity()) && first.rows[0][2] === '12', 'executed original');
  check(field('saved').value === latest && field('revision').textContent === original &&
        field('build').disabled && !field('open-hint').hidden, 'run history keeps pending choice');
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
    assert record['steps'][0]['outputs']['groups'][0]['sum'] == 12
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


MISSING_CHOICE = IDENTITY + r"""
  const csv = '大区,预算,实收\n东,4,40\n东,8,80\n';
  input('csv',csv); input('group','大区'); input('value','预算');
  const old = await save();
  input('value','实收');
  const latest = await save();
  field('saved').value = old;
  field('saved').dispatchEvent(new Event('change', {bubbles:true}));
  check(field('build').disabled && !field('open-hint').hidden, 'pending revision');
  await observe({lease:'ready', old, latest});
  await click('refresh');
  const selected = () => field('saved').selectedOptions[0]?.text;
  language('en');
  const english = selected();
  language('zh');
  const missing = {choice:field('saved').value, editor:field('revision').textContent, english,
    chinese:selected(), open:!field('open').disabled, build:!field('build').disabled,
    warning:field('saved-warning').innerText, hint:!field('open-hint').hidden};
  field('build').click();
  await wait('blocked build', () => true);
  await observe({lease:'restore', missing, capsule:field('capsule').value});
  await click('refresh');
  check(field('saved').value === old && field('revision').textContent === latest &&
        field('build').disabled && !field('open-hint').hidden, 'pending revision restored');
  const restored = selected();
  await click('open');
  check(selected() === restored && !restored.includes('无法核验'), 'opened revision keeps its restored label');
  check(field('revision').textContent === old && field('value').value === '预算' &&
        field('csv').value === csv, 'original graph and unchanged CSV');
  await click('build');
  await observe({built:field('capsule').value});
"""


@pytest.mark.parametrize('live_studio', [MISSING_CHOICE], indirect=True, ids=['missing-choice'])
def test_pending_revision_survives_incomplete_history(live_studio, record_property):
    observations, resume, accounts, _ = live_studio
    ready = observations.get(timeout=40)
    assert ready.get('lease') == 'ready', ready
    user = Workspace(accounts.data_root, accounts.list(only='alice')[0])
    path = user.graphs / (ready['old'] + '.json')
    saved = path.read_bytes()
    try:
        path.write_bytes(b'{}')
        resume.set()
        seen = observations.get(timeout=35)
        history = user.list()
    finally:
        path.write_bytes(saved)
        resume.set()
    record_property('partial_choice', json.dumps([ready, seen, history], ensure_ascii=False))
    assert history['unavailable_count'] == 1 and [g['revision'] for g in history['graphs']] == [ready['latest']]
    assert seen.get('lease') == 'restore', seen
    missing = seen['missing']
    assert missing['choice'] == ready['old'] and missing['editor'] == ready['latest']
    assert not (missing['build'] or missing['open'] or missing['hint'] or seen['capsule'] or history['capsules'])
    assert 'unavailable' in missing['english'] and '无法核验' in missing['chinese'] and missing['warning']
    done = observations.get(timeout=35)
    assert done.get('built'), done
    assert user.list()['capsules'] == [{'revision': ready['old'], 'capsule_id': done['built'], 'runs': []}]
    record_property('restored_choice', json.dumps(done))
