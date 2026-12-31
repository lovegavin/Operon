import {useEffect, useState} from 'react';
import type {Graph} from './types';
import type {PageId} from './studio/shared';
import {CORE_ENTRIES, P0_ENTRIES, P1_ENTRIES} from './studio/shared';
import {PlansPage} from './studio/PlansPage';
import {CapsulesPage} from './studio/CapsulesPage';
import {LibraryPage} from './studio/LibraryPage';
import {TreesPage} from './studio/TreesPage';
import {JobsPage} from './studio/JobsPage';
import {EnvironmentPage} from './studio/EnvironmentPage';
import {ExamplesPage} from './studio/ExamplesPage';
import {AssetsPage, ReceiptsPage, TemplatesPage, UsersPage, StoragePage, DiagnosticsPage, IndexesPage, GraphPage, ConnectionsPage, OperatorsPage, PublishingPage} from './studio/MorePages';
import {canWrite, useIdentity} from './studio/access';
import './studio.css';

const ALL = [...CORE_ENTRIES, ...P0_ENTRIES, ...P1_ENTRIES];

function pageFromHash(): PageId {
  const hash = window.location.hash;
  const match = /^#studio\/([a-z]+)/.exec(hash);
  const id = match?.[1] as PageId | undefined;
  return id && ALL.some(entry => entry.id === id) ? id : 'plans';
}

export function StudioConsole({graph, onClose, onOpenGraph}: {
  graph: Graph; onClose: () => void; onOpenGraph?: (graph: Graph) => void;
}) {
  const [page, setPage] = useState<PageId>(pageFromHash);
  const {identity, isAdmin, loading} = useIdentity();
  const write = canWrite(identity);

  useEffect(() => {
    const onHash = () => setPage(pageFromHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  const open = (id: PageId) => {
    setPage(id);
    window.location.hash = `studio/${id}`;
  };
  const render = () => {
    switch (page) {
      case 'plans': return <PlansPage/>;
      case 'capsules': return <CapsulesPage graph={graph}/>;
      case 'libraries': return <LibraryPage/>;
      case 'trees': return <TreesPage/>;
      case 'jobs': return <JobsPage/>;
      case 'environments': return <EnvironmentPage/>;
      case 'examples': return <ExamplesPage onOpenGraph={onOpenGraph} onClose={onClose}/>;
      case 'publishing': return <PublishingPage/>;
      case 'assets': return <AssetsPage/>;
      case 'graphs': return <GraphPage graph={graph} onBack={onClose}/>;
      case 'operators': return <OperatorsPage/>;
      case 'connections': return <ConnectionsPage/>;
      case 'results': return <JobsPage initialPage="results"/>;
      case 'receipts': return <ReceiptsPage/>;
      case 'templates': return <TemplatesPage/>;
      case 'users': return <UsersPage/>;
      case 'storage': return <StoragePage/>;
      case 'notifications': return <DiagnosticsPage/>;
      case 'diagnostics': return <DiagnosticsPage/>;
      case 'indexes': return <IndexesPage/>;
      default: return <PlansPage/>;
    }
  };
  const group = (title: string, entries: typeof ALL) => <div className="sc-nav-group">
    <h4>{title}</h4>
    {entries.map(entry => <button key={entry.id} className={`sc-nav-item ${page === entry.id ? 'active' : ''}`}
      onClick={() => open(entry.id)} title={entry.hint}><span>{entry.label}</span>{entry.hint && <small>{entry.hint}</small>}</button>)}
  </div>;
  return <div className="studio-console">
    <header className="sc-console-head">
      <div><h1>OperonSI 控制台</h1><p>以对象为中心：身份、关系、内容、状态与操作分块展示。</p></div>
      <div className="sc-actions">
        <span className="sc-muted" title={isAdmin ? '管理员：全部管理面板可见' : '普通用户：只读视图，管理面板仅管理员可用'}>
          {loading ? '读取身份…' : `${identity?.actor || '匿名'} · ${isAdmin ? '管理员' : '普通用户 · 只读'}`}
        </span>
        <button className="sc-btn" onClick={onClose}>返回画布</button>
      </div>
    </header>
    <div className="sc-console-body">
      <nav className="sc-nav" aria-label="对象导航">
        {group('对象', CORE_ENTRIES)}
        {group('运行与产物（P0）', P0_ENTRIES)}
        {group('治理与运维（P1）', P1_ENTRIES)}
      </nav>
      <main className="sc-main">{render()}</main>
    </div>
  </div>;
}
