"""Studio interaction with real analysis records at the execute boundary."""

import json
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from operonsi.analysis import Workspace, discover

STUDIO = Path(__file__).resolve().parents[1] / 'src/web/v0/studio'


def test_csv_analysis_in_browser(tmp_path):
    browser = next((exe for name in ('google-chrome', 'chromium', 'chromium-browser', 'chrome', 'msedge')
                    if (exe := shutil.which(name))), None)
    if not browser:
        pytest.skip('Chrome or Chromium required for the Studio browser regression')
    from runtime_assets import install
    install(tmp_path)
    workspace = Workspace(tmp_path, {'username': 'Alice', 'created_at': '2026-01-01'})
    catalog = discover()
    graph = deepcopy(catalog['example']['graph'])
    node = next(row for row in graph['nodes'] if row['operator']['operator_id'] == 'table.group')
    node['params'] = {'group': 'team', 'value': 'cost'}
    csv = 'team,cost\n<img onerror=alert(1)>,2\nB,4\nB,6\n'
    saved = workspace.save(json.dumps(graph))
    built = workspace.build(saved['revision'], json.dumps({'csv': csv}))
    record = workspace.run(built['capsule_id'])
    fixtures = {'discover': catalog, 'save': saved, 'show': saved, 'build': built,
                'run': record, 'result': record, 'export': workspace.export(record['capsule_id'], record['run_id']),
                'list': workspace.list(), 'csv': csv}
    for asset in ('app.js', 'style.css'):
        shutil.copyfile(STUDIO / asset, tmp_path / asset)
    page = tmp_path / 'index.html'
    markup = (STUDIO / page.name).read_text(encoding='utf-8')
    import re
    script = re.search(r'<script src="app\.js(?:\?[^"]*)?"></script>', markup).group()
    fixture = 'const records = ' + json.dumps(fixtures).replace('<', r'\u003c') + ';\n' + FIXTURE
    page.write_text(markup.replace(script, '<script>' + fixture + '</script>' + script), encoding='utf-8')
    run = subprocess.run([
        browser, '--headless', '--no-first-run', '--disable-background-networking',
        f'--user-data-dir={tmp_path / "profile"}', '--virtual-time-budget=10000',
        '--dump-dom', page.as_uri() + '#/analysis',
    ], capture_output=True, encoding='utf-8', timeout=30)
    assert run.returncode == 0, run.stderr
    assert '<body>analysis passed</body>' in run.stdout, run.stdout.split('<body')[-1][-900:]


FIXTURE = r"""
sessionStorage.setItem('operonsi.token', 'test');
const browserFetch = window.fetch.bind(window), calls = [];
let failure, stall;
window.fetch = async (url, options) => {
  if (url.startsWith('blob:')) return browserFetch(url, options);
  const body = JSON.parse(options.body || '{}');
  let result = body.command === 'auth.profile' ? {username:'Alice', role:'user'} : {};
  if (body.command?.startsWith('analysis.')) {
    const action = body.command.split('.')[1];
    calls.push({url, action, args:body.args});
    if (failure && action === 'run') return Response.json({ok:false, error:failure});
    if (stall && action === 'export') await stall;
    result = records[action];
  }
  return Response.json({ok:true, result});
};
function check(ok, msg) { if (!ok) throw new Error(msg); }
const fieldA = name => document.getElementById(`analysis-${name}`);
function inputA(name, text) {
  fieldA(name).value = text;
  fieldA(name).dispatchEvent(new Event('input', {bubbles:true}));
}
async function settled() {
  for (let i=0; i<100; i++) {
    await new Promise(resolve => setTimeout(resolve, 10));
    if (!document.querySelector('#page-analysis').hidden && !fieldA('controls').disabled) return;
  }
  throw new Error('Studio did not settle');
}
async function verifyAnalysis() {
  await settled();
  const {revision, capsule_id:capsule, run_id:run} = records.run;
  const last = action => calls.filter(c => c.action === action).at(-1)?.args;
  check(!fieldA('csv').value && !fieldA('group').value && !fieldA('value').value &&
        !fieldA('example') && fieldA('build').disabled && fieldA('quick').disabled, 'empty inputs');
  check(!last('run') && !last('save') && !last('build'), 'implicit side effect');
  inputA('group','team'); inputA('value','team');
  check(fieldA('save').disabled, 'duplicate parameters');
  inputA('value','cost'); inputA('csv', records.csv);
  fieldA('save').click(); await settled();
  const graph = JSON.parse(last('save').graph);
  const params = graph.nodes.find(row => row.operator.operator_id === 'table.group').params;
  check(params.group === 'team' && params.value === 'cost' && !last('save').graph.includes('onerror'), 'graph');
  check(fieldA('revision').textContent === revision && !last('build'), 'revision');
  inputA('value','other'); check(fieldA('build').disabled, 'draft cannot build');
  fieldA('open').click(); await settled();
  check(last('show').revision === revision && fieldA('value').value === 'cost' && fieldA('csv').value === records.csv, 'open');
  fieldA('build').click(); await settled();
  check(last('build').revision === revision && JSON.parse(last('build').inputs).csv === records.csv && !last('run'), 'build');
  fieldA('run').click(); fieldA('run').click(); await settled();
  const request_id = last('run')?.request_id;
  check(calls.filter(c => c.action === 'run').length === 1 && typeof request_id === 'string' &&
        /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$/.test(request_id) &&
        JSON.stringify(last('run')) === JSON.stringify({capsule,request_id}), 'local only');
  check(!fieldA('result').hidden && fieldA('run-id').value === run, 'run: '+fieldA('status').textContent);
  check(fieldA('rows').rows[1].cells[3].textContent === '5' && !fieldA('rows').querySelector('img'), 'escaped rows');
  check(fieldA('report').textContent === records.run.result.report && !fieldA('report').querySelector('img'), 'escaped report');
  await fieldA('chart').decode();
  check(fieldA('chart').naturalWidth > 0 && !fieldA('result').querySelector('svg'), 'image isolation');
  check(!fieldA('download-groups').hasAttribute('href') && fieldA('groups-log').innerText.includes('grouped.groups'),
        'group log stays separate');
  for (const key of ['chart','report']) {
    const link = fieldA('download-'+key);
    check(link.download && link.href.startsWith('blob:') && (await (await fetch(link.href)).text()).length, key);
  }
  for (const lang of ['zh','en']) {
    document.querySelector('#lang').value = lang;
    document.querySelector('#lang').dispatchEvent(new Event('change'));
    check(fieldA('run').textContent === (lang === 'zh' ? '在本根运行' : 'Run locally'), 'language');
    check(fieldA('report').textContent === records.run.result.report, 'unchanged report');
  }
  inputA('csv', 'different');
  check(fieldA('result').hidden && !fieldA('download-chart').hasAttribute('href') && fieldA('run').disabled, 'invalidate');
  inputA('capsule', capsule); inputA('run-id', run);
  fieldA('lookup').click(); await settled();
  check(last('export').capsule === capsule && last('export').run === run && !fieldA('result').hidden, 'lookup');
  const current = records.show.graph;
  records.show.graph = {...current, outputs:{different:'summary.report'}};
  fieldA('open').click(); await settled();
  check(fieldA('status').textContent.includes('Only CSV') && fieldA('value').value === 'cost', 'unrelated graph');
  records.show.graph = current;
  records.export.run_id = 'different';
  fieldA('lookup').click(); await settled();
  check(fieldA('result').hidden && !fieldA('download-chart').hasAttribute('href'), 'mismatched export');
  records.export.run_id = run;
  const chartFile = records.export.files['chart.svg'], originalChart = structuredClone(chartFile);
  chartFile.bytes += 1;
  fieldA('lookup').click(); await settled();
  check(fieldA('result').hidden && !fieldA('download-groups').hasAttribute('href'), 'wrong length');
  Object.assign(chartFile, originalChart, {sha256:'0'.repeat(64)});
  fieldA('lookup').click(); await settled();
  check(fieldA('result').hidden && !fieldA('download-report').hasAttribute('href'), 'wrong digest');
  chartFile.content = '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</scr' + 'ipt></svg>';
  const bytes = new TextEncoder().encode(chartFile.content);
  chartFile.bytes = bytes.length;
  chartFile.sha256 = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
    b => b.toString(16).padStart(2, '0')).join('');
  fieldA('lookup').click(); await settled();
  check(fieldA('result').hidden && !fieldA('download-chart').hasAttribute('href'), 'unsafe SVG');
  Object.assign(chartFile, originalChart);
  failure = {message:'invalid number', detail:{run_id:'failed-run', capsule_id:capsule}};
  fieldA('run').click(); await settled();
  check(fieldA('run-id').value === 'failed-run' && fieldA('result').hidden &&
        fieldA('status').textContent.includes('invalid number'), 'failed run');
  check(calls.every(c => c.url === '/api/execute'), 'local endpoint');
  records.discover.example = null;
  analysisPage.reset(); fieldA('refresh').click(); await settled();
  check(!fieldA('example') && fieldA('quick').disabled && fieldA('capsules').options.length, 'history without operators');
  inputA('capsule', capsule);
  let release;
  stall = new Promise(resolve => { release = resolve; });
  inputA('run-id',run); fieldA('lookup').click();
  document.querySelector('#logout').click(); release();
  await new Promise(resolve => setTimeout(resolve, 40));
  check(!fieldA('csv').value && !fieldA('capsule').value && !fieldA('run-id').value && !fieldA('graph').textContent &&
        !fieldA('report').textContent && fieldA('result').hidden && !fieldA('saved').options.length, 'logout race');
}
window.addEventListener('load', () => verifyAnalysis().then(() => document.body.textContent = 'analysis passed')
  .catch(error => document.body.textContent = String(error) + ' ' + error.stack));
"""
