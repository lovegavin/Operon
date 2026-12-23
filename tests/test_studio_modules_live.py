"""Account-bound historical graph browsing in Studio. See docs/protocol/graph.md."""

import pytest

from legacy_graph_fixture import seed_graph
from test_graphs_v0 import graph_document
from test_studio_analysis_live import live_studio, studio_chrome


SCENARIO = r"""
  const root = doc.querySelector('#modules-root');
  const nav = () => doc.querySelector('a[href="#/modules"]').click();
  const row = id => [...root.querySelectorAll('tbody tr')].find(tr => tr.cells[0].textContent === id);
  const show = id => row(id).querySelector('button').click();
  const notice = () => root.querySelector('#module-action-result');
  await observe({lease: true});
  nav();
  await wait('first graph', () => row('alicegraph'));
  check(!row('bobgraph') && row('alicegraph').cells[1].textContent === '2', 'visible revision');
  show('alicegraph');
  await wait('show revision', () => notice()?.dataset.ok === 'true' && row('alicegraph'));
  check(notice().textContent.includes('Alice-private') && notice().dataset.command === 'graph.show', 'detail');
  const win = doc.defaultView, send = win.fetch;
  const pending = [];
  win.fetch = async function(url, init) {
    const reply = await send.call(this, url, init);
    const cmd = String(url).endsWith('/api/execute') && JSON.parse(init.body).command;
    if (cmd === 'graph.show' || cmd === 'graph.list') {
      const body = await reply.clone().json();
      if (body.ok && JSON.stringify(body.result).includes('Alice-private'))
        await new Promise(release => pending.push({cmd, release}));
    }
    return reply;
  };
  show('alicegraph');
  await wait('hold graph detail', () => pending.length === 1);
  doc.querySelector('a[href="#/analysis"]').click();
  await wait('back to analysis', () => !doc.querySelector('#page-analysis').hidden);
  nav();
  await wait('hold graph listing', () => pending.length === 2);
  await logout();
  check(!root.textContent.trim(), 'stale DOM after sign-out');
  doc.querySelector('#login-account').value = 'bob';
  doc.querySelector('#login-password').value = 'Bob-Test-12345';
  doc.querySelector('#login-form').requestSubmit();
  await wait('second graph', () => row('bobgraph'));
  for (const response of pending.reverse()) {
    response.release();
    await new Promise(resolve => setTimeout(resolve, 150));
    check(!root.textContent.includes('Alice-private') && !row('alicegraph') && !notice(), 'late response');
  }
  show('bobgraph');
  await wait('Bob detail', () => notice()?.textContent.includes('Bob-private'));
  check(!root.textContent.includes('Alice-private') && !row('alicegraph'), 'late state');
  await observe({held:pending.map(r => r.cmd)});
"""


@pytest.mark.parametrize("live_studio", [SCENARIO], indirect=True, ids=["historical-graphs"])
def test_studio_graph_history_does_not_cross_sessions(live_studio, tmp_path):
    observations, resume, _, _ = live_studio
    assert observations.get(timeout=40) == {"lease": True}
    data = tmp_path / "data"
    for name in ("Alice", "Alice", "Bob"):
        seed_graph(data, graph_document(graph_id=name.lower() + "graph", name=name + "-private"),
                   created_by=name.lower())
    resume.set()
    outcome = observations.get(timeout=60)
    assert outcome == {"held": ["graph.list", "graph.show"]}, outcome
    assert not list((data / "mailbox" / "graph").rglob("*.json"))
