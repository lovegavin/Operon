import {useCallback, useEffect, useMemo, useState} from 'react';
import type {Graph} from '../types';
import {studioApi} from '../studioApi';
import type {ExampleGraph} from '../studioModel';
import {Badge, Block, Empty, ErrorNote, Field, formatBytes, when} from './shared';

export function ExamplesPage({onOpenGraph, onClose}: {onOpenGraph?: (graph: Graph) => void; onClose: () => void}) {
  const [examples, setExamples] = useState<ExampleGraph[]>([]);
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState<ExampleGraph | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');

  const load = useCallback(() => {
    studioApi.examples().then(value => {
      const list = value.examples || [];
      setExamples(list);
      setSelected(current => current || list[0] || null);
    }).catch(setError);
  }, []);
  useEffect(load, [load]);
  const filtered = useMemo(() => examples.filter(item => !query.trim() ||
    `${item.id} ${item.title} ${(item.tags || []).join(' ')}`.toLowerCase().includes(query.toLowerCase())), [examples, query]);

  const open = async () => {
    if (!selected) return;
    setBusy(true); setError(null); setMessage('');
    try {
      const result = await studioApi.openExample(selected.id);
      const graph = result.graph as Graph;
      if (!onOpenGraph) {setMessage('已读取示例图，但当前画布未接收入口。'); return;}
      onOpenGraph({...graph, name: result.title || selected.title || graph.name});
      onClose();
    } catch (reason) {setError(reason);} finally {setBusy(false);}
  };

  const operatorCount = (item: ExampleGraph) => Array.isArray(item.operators) ? item.operators.length : (item.operators ?? '—');

  return <div className="sc-split">
    <aside className="sc-list">
      <header className="sc-page-head"><div><h2>示例图库</h2><p>整图示例，打开后节点全部内联，不出现路线节点。</p></div></header>
      <input className="sc-search" placeholder="搜索标题 / 标签" value={query} onChange={event => setQuery(event.target.value)}/>
      <ErrorNote error={error} onRetry={load}/>
      {filtered.length === 0 ? <Empty title="暂无示例图" hint="后端 /api/examples 返回空；请确认示例图子服务已就绪。"/> :
        <ul className="sc-object-list">{filtered.map(item => <li key={item.id}>
          <button className={`sc-object-row ${selected?.id === item.id ? 'active' : ''}`} onClick={() => setSelected(item)}>
            <span><strong>{item.title}</strong><small>{item.description || item.id}</small></span>
            <Badge tone={item.assets_ready ? 'green' : 'amber'}>{item.assets_ready ? '资产就绪' : '资产未就绪'}</Badge>
          </button></li>)}</ul>}
    </aside>
    <main className="sc-detail-pane">
      {!selected ? <Empty title="选择一个示例图" hint="右侧展示示例内容与“打开为新工作流”。"/> : <>
        <header className="sc-page-head"><div><h2>{selected.title}</h2><p>{selected.description || '整图示例'}</p></div>
          <div className="sc-actions"><button className="sc-btn primary" disabled={busy} onClick={() => void open()}>打开为新工作流</button></div></header>
        {message && <p className="sc-notice">{message}</p>}
        <Block title="身份">
          <div className="sc-grid"><Field label="ID" mono>{selected.id}</Field><Field label="版本">{selected.version || '—'}</Field>
            <Field label="标签">{(selected.tags || []).join('、') || '—'}</Field><Field label="包含算子">{operatorCount(selected)}</Field>
            <Field label="资产计划" mono>{selected.asset_plan || '无'}</Field>
            <Field label="资产状态"><Badge tone={selected.assets_ready ? 'green' : 'amber'}>{selected.assets_ready ? '就绪' : '未就绪'}</Badge></Field></div>
        </Block>
        <Block title="内容结构">
          <p className="sc-muted">示例 = graph + parameters + asset-plan + 可选输入。打开后成为普通可编辑图，节点内联，不引入路线/route 节点。</p>
        </Block>
        <Block title="关系"><p className="sc-muted">模板图包含 {operatorCount(selected)} 个算子节点；依赖资产由示例资产计划声明。</p></Block>
      </>}
    </main>
  </div>;
}
