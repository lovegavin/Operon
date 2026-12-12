import {useCallback, useEffect, useState} from 'react';
import {studioApi} from '../studioApi';
import type {EnvironmentJob, EnvironmentStatus} from '../api';
import {Badge, Block, Empty, ErrorNote, Field, formatBytes, StatusBadge, when} from './shared';
import {AdminOnly} from './access';

export function EnvironmentPage() {
  const [environments, setEnvironments] = useState<EnvironmentStatus[]>([]);
  const [operations, setOperations] = useState<EnvironmentJob[]>([]);
  const [selected, setSelected] = useState<string>('');
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    studioApi.environments().then(value => {
      setEnvironments(Object.values(value.environments || {}));
      setOperations(value.operations || []);
      setSelected(current => current || Object.keys(value.environments || {})[0] || '');
    }).catch(setError);
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    if (!operations.some(job => job.status === 'running')) return;
    const timer = setInterval(load, 2000);
    return () => clearInterval(timer);
  }, [operations, load]);

  const record = environments.find(env => env.name === selected) || null;
  const act = async (kind: 'prepare' | 'retry' | 'cancel' | 'log') => {
    if (!record) return;
    setBusy(true); setError(null);
    try {
      if (kind === 'prepare') await studioApi.prepareEnvironments([record.name]);
      if (kind === 'retry') await studioApi.retryEnvironment(record.name);
      if (kind === 'cancel') await studioApi.cancelEnvironment(record.name);
      if (kind === 'log') {const text = await studioApi.environmentLog(record.name); setError(text || '暂无日志');}
      load();
    } catch (reason) {setError(reason);} finally {setBusy(false);}
  };

  return <div className="sc-split">
    <aside className="sc-list">
      <header className="sc-page-head"><div><h2>环境</h2><p>安装前可见依赖来源与安装方式。</p></div></header>
      <div className="sc-inline"><button className="sc-btn" onClick={load}>刷新</button><span className="sc-muted">{environments.length} 个环境</span></div>
      <ErrorNote error={error} onRetry={load}/>
      {environments.length === 0 ? <Empty title="尚未发现环境" hint="运行工作流或刷新后会列出所需环境。"/> :
        <ul className="sc-object-list">{environments.map(env => <li key={env.name}>
          <button className={`sc-object-row ${selected === env.name ? 'active' : ''}`} onClick={() => setSelected(env.name)}>
            <span><strong>{env.title || env.name}</strong><small>{env.python} · {env.imports?.length || 0} 个依赖</small></span>
            <StatusBadge status={env.status}/>
          </button>
        </li>)}</ul>}
    </aside>
    <main className="sc-detail-pane">
      {!record ? <Empty title="选择一个环境" hint="右侧显示状态、依赖来源与安装动作。"/> : <>
        <header className="sc-page-head"><div><h2>{record.title || record.name}</h2><p>{record.python} · {record.location || '未安装'}</p></div>
          <div className="sc-actions"><StatusBadge status={record.status}/>
            <AdminOnly title="环境安装" hint="准备/安装、重试与取消环境仅管理员可用。">
              <div className="sc-row-actions">
                <button className="sc-btn primary" disabled={busy} onClick={() => act('prepare')}>准备 / 安装</button>
                <button className="sc-btn" disabled={busy} onClick={() => act('retry')}>重试</button>
                <button className="sc-btn danger" disabled={busy || !['queued', 'installing'].includes(record.status)} onClick={() => act('cancel')}>取消</button>
              </div>
            </AdminOnly>
            <button className="sc-btn" onClick={() => act('log')}>日志</button>
          </div></header>
        {record.error && <ErrorNote error={record.error}/>}
        <Block title="身份">
          <div className="sc-grid">
            <Field label="名称" mono>{record.name}</Field>
            <Field label="Python">{record.python}</Field>
            <Field label="解释器" mono>{record.interpreter || '—'}</Field>
            <Field label="安装位置" mono>{record.location || '—'}</Field>
            <Field label="规格哈希" mono>{record.spec_sha256 || '—'}</Field>
            <Field label="大小">{formatBytes(record.size_bytes)}</Field>
            <Field label="更新时间">{when(record.updated_at)}</Field>
            <Field label="使用方">{record.used_by?.join('、') || '—'}</Field>
          </div>
        </Block>
        <Block title="依赖（安装前可见）" aside={<span className="sc-muted">来源：环境规格 imports · 方式：后端准备队列（pip/uv 由后端决定）</span>}>
          {record.imports?.length ? <table className="sc-table"><thead><tr><th>依赖</th><th>来源</th><th>方式</th><th>状态</th></tr></thead><tbody>
            {record.imports.map(name => <tr key={name}><td><code>{name}</code></td><td>环境规格 imports</td><td>自动安装</td>
              <td><StatusBadge status={record.status === 'ready' ? 'ready' : record.status}/></td></tr>)}
          </tbody></table> : <Empty title="没有声明依赖" hint="这个环境不需要额外导入。"/>}
        </Block>
        <Block title="安装任务" aside={<span className="sc-muted">{operations.length} 条</span>}>
          {operations.length === 0 ? <p className="sc-muted">当前没有安装任务。</p> : <table className="sc-table"><thead><tr><th>ID</th><th>环境</th><th>状态</th><th>阶段</th><th>开始</th><th>结束</th></tr></thead><tbody>
            {operations.map(job => <tr key={job.id}><td><code>{job.id}</code></td><td>{job.name}</td><td><StatusBadge status={job.status}/></td>
              <td>{job.phase || job.detail || '—'}</td><td>{when(job.started_at)}</td><td>{when(job.finished_at)}</td></tr>)}
          </tbody></table>}
        </Block>
      </>}
    </main>
  </div>;
}
