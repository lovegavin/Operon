import {useCallback, useEffect, useState} from 'react';
import {studioApi} from '../studioApi';
import type {Job} from '../types';
import {Badge, Block, Empty, ErrorNote, Field, formatBytes, StatusBadge, when} from './shared';
import {useIdentity} from './access';

export function JobsPage({initialPage}: {initialPage?: 'jobs' | 'results'}) {
  const resultsOnly = initialPage === 'results';
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selected, setSelected] = useState<Job | null>(null);
  const [consoleText, setConsoleText] = useState('');
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const {isAdmin} = useIdentity();

  const load = useCallback(() => {
    studioApi.jobs().then(value => {
      const list = Array.isArray(value) ? value : [];
      setJobs(list);
      setSelected(current => current || list[0] || null);
    }).catch(setError);
  }, []);
  useEffect(load, [load]);
  useEffect(() => {const timer = setInterval(load, 5000); return () => clearInterval(timer);}, [load]);
  useEffect(() => {
    if (!selected) {setConsoleText(''); return;}
    studioApi.jobConsole(selected.id).then(setConsoleText).catch(reason => setConsoleText(String(reason?.message || reason)));
  }, [selected]);

  const cancel = async () => {
    if (!selected) return;
    setBusy(true);
    try {await studioApi.cancelJob(selected.id); load();} catch (reason) {setError(reason);} finally {setBusy(false);}
  };

  return <div className="sc-split">
    <aside className="sc-list">
      <header className="sc-page-head"><div><h2>{resultsOnly ? '结果 / 产物' : '运行 / 任务'}</h2>
        <p>{resultsOnly ? '已完成任务的产物入口。' : '作业状态、控制台与取消。'}</p></div></header>
      <div className="sc-inline"><button className="sc-btn" onClick={load}>刷新</button><span className="sc-muted">{jobs.length} 个作业</span></div>
      <ErrorNote error={error} onRetry={load}/>
      {jobs.length === 0 ? <Empty title="暂无作业" hint="从画布运行工作流后，状态会出现在这里。"/> :
        <ul className="sc-object-list">{jobs.map(job => <li key={job.id}>
          <button className={`sc-object-row ${selected?.id === job.id ? 'active' : ''}`} onClick={() => setSelected(job)}>
            <span><strong>{job.name || job.id}</strong><small>{job.id}</small></span>
            <StatusBadge status={job.status}/>
          </button>
        </li>)}</ul>}
    </aside>
    <main className="sc-detail-pane">
      {!selected ? <Empty title="选择一个作业" hint="右侧显示状态、控制台与产物。"/> : <>
        <header className="sc-page-head"><div><h2>{selected.name || selected.id}</h2><p><code>{selected.id}</code></p></div>
          <div className="sc-actions"><StatusBadge status={selected.status}/>
            {['queued', 'preparing', 'uploading', 'waiting_connection', 'running'].includes(selected.status) &&
              <button className="sc-btn danger" disabled={busy || !isAdmin}
                title={isAdmin ? '取消任务' : '仅管理员可取消任务'} onClick={cancel}>取消任务</button>}
          </div></header>
        {selected.error && <ErrorNote error={selected.error}/>}
        <Block title="状态">
          <div className="sc-grid">
            <Field label="状态"><StatusBadge status={selected.status}/></Field>
            <Field label="开始">{when(selected.created_at)}</Field>
            <Field label="结束">{when(selected.finished_at)}</Field>
            <Field label="进度">{selected.progress ? `${selected.progress.phase} ${selected.progress.completed}/${selected.progress.total}${selected.progress.percent !== undefined ? ` · ${selected.progress.percent}%` : ''}` : '—'}</Field>
          </div>
        </Block>
        <Block title={resultsOnly ? '产物' : '控制台'} aside={<span className="sc-muted">只读</span>}>
          {resultsOnly ? (selected.summary?.steps?.length ? <ul className="sc-lines">{selected.summary.steps.map(step => <li key={step.name}>
            <strong>{step.name}</strong><span>{step.export_path}</span>
            {(step.figures || []).map(figure => <small key={figure.path}>{figure.filename} · {formatBytes(undefined)}</small>)}
          </li>)}</ul> : <Empty title="没有产物摘要" hint="任务完成后后端会记录导出产物。"/>) :
            <pre className="sc-log">{consoleText || '暂无控制台输出'}</pre>}
        </Block>
        {!resultsOnly && <details className="sc-details"><summary>原始作业 JSON</summary><pre className="sc-json">{JSON.stringify(selected, null, 2)}</pre></details>}
      </>}
    </main>
  </div>;
}
