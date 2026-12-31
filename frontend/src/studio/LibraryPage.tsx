import {useEffect, useMemo, useRef, useState} from 'react';
import {api} from '../api';
import {studioApi} from '../studioApi';
import type {LibraryBuildJob, LibraryStateView} from '../studioModel';
import type {LocalListing, PluginOperation, RemoteLibraryCheck, RemoteLibraryOperation, RemoteStatus} from '../types';
import {Badge, Block, Empty, ErrorNote, StatusBadge, formatBytes, useAsync, when} from './shared';
import {AdminNotice, AdminOnly, useIdentity} from './access';

type RemoteCheck = RemoteLibraryCheck;

function PackageRow({name, version, installed, source}: {name: string; version?: string; installed?: boolean; source?: string}) {
  return <tr>
    <td><code>{name}</code></td>
    <td>{version || '—'}</td>
    <td>{installed !== false ? <Badge tone="ok">已安装</Badge> : <Badge tone="warn">未安装（版本过期）</Badge>}</td>
    <td className="sc-muted">{source || '—'}</td>
  </tr>;
}

export function LibraryPage() {
  const [state, setState] = useState<LibraryStateView | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState('');
  const [jobs, setJobs] = useState<LibraryBuildJob[]>([]);
  const [source, setSource] = useState('');
  const [name, setName] = useState('');
  const [version, setVersion] = useState('');
  const [operator, setOperator] = useState('');
  const [output, setOutput] = useState('');
  const [browse, setBrowse] = useState<LocalListing | null>(null);
  const [browseError, setBrowseError] = useState<unknown>(null);
  const [importing, setImporting] = useState<PluginOperation | null>(null);
  const [remote, setRemote] = useState<RemoteStatus[]>([]);
  const [remoteId, setRemoteId] = useState('');
  const [remoteCheck, setRemoteCheck] = useState<RemoteCheck | null>(null);
  const [remoteOp, setRemoteOp] = useState<RemoteLibraryOperation | null>(null);
  const [remoteError, setRemoteError] = useState<unknown>(null);
  const wheelInput = useRef<HTMLInputElement | null>(null);
  const {isAdmin, loading: identityLoading} = useIdentity();
  const canAdmin = isAdmin && !identityLoading;

  const refresh = () => {
    setError(null);
    studioApi.libraryState().then(setState).catch(setError);
    studioApi.libraryJobs().then(value => setJobs(value.jobs || [])).catch(() => undefined);
    api.remoteStatus().then(setRemote).catch(() => undefined);
  };
  useEffect(refresh, []);

  // 打包任务运行中轮询；完成后刷新库状态。
  const running = jobs.some(job => job.status === 'queued' || job.status === 'running');
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => {
      studioApi.libraryJobs().then(value => {
        setJobs(value.jobs || []);
        if (!(value.jobs || []).some(job => job.status === 'queued' || job.status === 'running')) refresh();
      }).catch(() => undefined);
    }, 1500);
    return () => window.clearInterval(timer);
  }, [running]);

  // 远端库操作轮询。
  const remoteRunning = remoteOp?.status === 'running';
  useEffect(() => {
    if (!remoteId) return;
    api.remoteLibraryStatus(remoteId).then(setRemoteOp).catch(() => undefined);
  }, [remoteId]);
  useEffect(() => {
    if (!remoteId || !remoteRunning) return;
    const timer = window.setInterval(() => {
      api.remoteLibraryStatus(remoteId).then(setRemoteOp).catch(() => undefined);
    }, 1200);
    return () => window.clearInterval(timer);
  }, [remoteId, remoteRunning]);

  const loadBrowse = (path: string) => {
    setBrowseError(null);
    api.browsePath(path || '~', true).then(setBrowse).catch(setBrowseError);
  };

  const startBuild = async () => {
    setNotice(''); setError(null);
    if (!source.trim()) { setError(new Error('请选择本地包目录。')); return; }
    if (!name.trim() || !version.trim()) { setError(new Error('包名与版本不能为空。')); return; }
    try {
      const result = await studioApi.libraryBuild(source.trim(), name.trim(), version.trim(), output.trim(), operator.trim());
      setNotice(`打包任务已创建：${result.job.id}`);
      setJobs(previous => [result.job, ...previous]);
    } catch (reason) { setError(reason); }
  };

  const importWheel = async (file: File | undefined) => {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith('.whl')) { setError(new Error('只允许导入 .whl 算子库包。')); return; }
    setError(null); setNotice('');
    try {
      const operation = await studioApi.installPlugin(file);
      setImporting(operation);
      setNotice(`正在安装 ${file.name}…`);
      pollPlugin(operation.id);
    } catch (reason) { setError(reason); }
  };

  const pollPlugin = (id: string) => {
    const tick = () => api.pluginOperation(id).then(operation => {
      setImporting(operation);
      if (operation.status === 'running') window.setTimeout(tick, 1200);
      else { refresh(); setNotice(operation.error || '算子库导入完成。'); }
    }).catch(reason => setError(reason));
    tick();
  };

  const checkRemote = async () => {
    if (!remoteId) return;
    setRemoteError(null);
    try { setRemoteCheck(await api.checkRemoteLibrary(remoteId)); }
    catch (reason) { setRemoteError(reason); }
  };
  const installRemote = async () => {
    if (!remoteId || !remoteCheck) return;
    setRemoteError(null);
    try {
      setRemoteOp(await api.installRemoteLibrary(remoteId, {
        packages: (remoteCheck.packages || []).filter(item => item.selectable !== false).map(item => item.name),
        local_revision: remoteCheck.local_revision || '',
        remote_revision: remoteCheck.remote_revision || '',
      }));
    } catch (reason) { setRemoteError(reason); }
  };
  const syncRemote = async () => {
    if (!remoteId) return;
    setRemoteError(null);
    try { setRemoteOp(await api.syncRemoteLibrary(remoteId)); refresh(); }
    catch (reason) { setRemoteError(reason); }
  };

  const packages = useMemo(() => {
    const rows = (state?.packages || []) as {name?: string; version?: string; installed?: boolean; source?: string; path?: string}[];
    return rows.map(item => ({name: String(item.name || item.path || '未命名'), version: item.version, installed: item.installed, source: item.source}));
  }, [state]);
  const wheels = useMemo(() => {
    const raw = state?.wheels;
    return Array.isArray(raw) ? raw as {name?: string; version?: string; built_at?: string; source?: string; size?: number}[] : [];
  }, [state]);

  return <div className="sc-page">
    <header className="sc-page-head">
      <div>
        <h2>算子库</h2>
        <p>安装、打包、同步算子库；库版本在包上，算子没有独立版本。</p>
      </div>
      <div className="sc-actions">
        <button className="sc-btn" onClick={refresh}>刷新</button>
        <button className="sc-btn sc-btn-ghost" disabled={!canAdmin}
          title={canAdmin ? '导入 .whl 算子库包' : '仅管理员可导入和安装算子库'}
          onClick={() => wheelInput.current?.click()}>导入 .whl</button>
        <input ref={wheelInput} type="file" accept=".whl" hidden disabled={!canAdmin}
          onChange={event => { void importWheel(event.target.files?.[0]); event.target.value = ''; }} />
      </div>
    </header>

    {!canAdmin && !identityLoading && <AdminNotice title="算子库管理" hint="导入 .whl、打包/恢复构建与远端库同步仅管理员可用；下面是只读视图，已安装包与构建状态仍可查看。" />}
    {notice && <div className="sc-notice">{notice}</div>}
    <ErrorNote error={error} onRetry={refresh} />
    <ErrorNote error={importing?.error ? new Error(importing.error) : null} />
    {browseError ? <ErrorNote error={browseError} /> : null}

    <Block title="库身份" aside={<Badge tone={state?.error ? 'bad' : 'ok'}>{state?.error ? '异常' : '可用'}</Badge>}>
      {state ? <div className="sc-grid">
        <div><span className="sc-muted">库名</span><strong>{(state.library as {name?: string})?.name || '—'}</strong></div>
        <div><span className="sc-muted">库版本</span><strong>{(state.library as {version?: string})?.version || '—'}</strong></div>
        <div><span className="sc-muted">安装根</span><code>{state.store || state.root || '—'}</code></div>
        <div><span className="sc-muted">包数</span><strong>{packages.length}</strong></div>
        <div><span className="sc-muted">索引时间</span><strong>{when(state.synced_at)}</strong></div>
      </div> : <Empty title="正在读取算子库…" />}
      {state?.error && <div className="sc-warn-box">{state.error}</div>}
    </Block>

    <Block title="已安装包" aside={<span className="sc-muted">{packages.length} 个</span>}>
      {packages.length === 0 ? <Empty title="还没有安装任何算子库" hint="导入 .whl，或从本地包目录打包。" /> :
        <table className="sc-table"><thead><tr><th>包名</th><th>版本</th><th>状态</th><th>来源</th></tr></thead>
          <tbody>{packages.map(item => <PackageRow key={`${item.name}@${item.version || ''}`} {...item} />)}</tbody></table>}
    </Block>

    <Block title="打包任务" aside={<span className="sc-muted">{jobs.length} 个</span>}>
      <AdminOnly title="打包任务" hint="选择本地包目录、开始打包与浏览服务器路径仅管理员可用。">
      <div className="sc-form">
        <label className="sc-field"><span>本地包目录（服务器路径）</span>
          <div className="sc-inline"><input value={source} onChange={event => setSource(event.target.value)} placeholder="例如 /home/me/operators" />
            <button className="sc-btn" onClick={() => loadBrowse(source || '~')}>浏览</button></div>
        </label>
        <label className="sc-field"><span>包名</span><input value={name} onChange={event => setName(event.target.value)} placeholder="operonsi-example" /></label>
        <label className="sc-field"><span>版本</span><input value={version} onChange={event => setVersion(event.target.value)} placeholder="1.0.0" /></label>
        <label className="sc-field"><span>单算子（可选）</span><input value={operator} onChange={event => setOperator(event.target.value)} placeholder="只打包一个算子时填算子名" /></label>
        <label className="sc-field"><span>输出目录（可选）</span><input value={output} onChange={event => setOutput(event.target.value)} placeholder="默认库缓存" /></label>
        <div className="sc-actions"><button className="sc-btn sc-btn-primary" onClick={() => void startBuild()}>开始打包</button></div>
      </div>
      {browse && <div className="sc-browser">
        <div className="sc-browser-head"><code>{browse.path}</code>
          <button className="sc-link" onClick={() => setBrowse(null)}>关闭</button></div>
        {browse.parent && <button className="sc-link" onClick={() => loadBrowse(browse.parent || '')}>↑ 上级</button>}
        <div className="sc-browser-list">{browse.entries.map(entry => <button key={entry.path} className="sc-link"
          onClick={() => { if (entry.directory) loadBrowse(entry.path); else { setSource(entry.path); setBrowse(null); } }}>
          {entry.directory ? '▸ ' : ''}{entry.name}{entry.directory ? '/' : ` · ${formatBytes(entry.bytes)}`}
        </button>)}</div>
      </div>}
      </AdminOnly>
      {jobs.length === 0 ? <Empty title="还没有打包任务" hint="选择本地包目录并开始打包。" /> :
        <table className="sc-table"><thead><tr><th>文件名</th><th>来源</th><th>目标</th><th>时间</th><th>状态</th><th>操作</th></tr></thead>
          <tbody>{jobs.map(job => <tr key={job.id}>
            <td>{job.name || job.id}</td>
            <td className="sc-muted">{job.source || '—'}</td>
            <td className="sc-muted">{job.output || '默认库缓存'}</td>
            <td>{when(job.started_at)}{job.finished_at ? ` → ${when(job.finished_at)}` : ''}</td>
            <td><StatusBadge status={job.status} />{job.error && <div className="sc-error-inline">{job.error}</div>}</td>
            <td className="sc-actions">{job.status === 'queued' && <button className="sc-btn" disabled={!canAdmin}
              title={canAdmin ? '取消构建任务' : '仅管理员可取消构建任务'}
              onClick={() => void studioApi.cancelLibraryJob(job.id).then(refresh).catch(setError)}>取消</button>}
              {(job.status === 'failed' || job.status === 'cancelled') && <button className="sc-btn" disabled={!canAdmin}
                title={canAdmin ? '恢复构建任务' : '仅管理员可恢复构建任务'}
                onClick={() => void studioApi.resumeLibraryJob(job.id).then(refresh).catch(setError)}>恢复</button>}</td>
          </tr>)}</tbody></table>}
      {wheels.length > 0 && <details className="sc-details"><summary>已构建的 wheel（{wheels.length}）</summary>
        <table className="sc-table"><thead><tr><th>文件</th><th>版本</th><th>大小</th><th>来源</th><th>构建时间</th></tr></thead>
          <tbody>{wheels.map(wheel => <tr key={wheel.name}><td><code>{wheel.name}</code></td><td>{wheel.version || '—'}</td>
            <td>{formatBytes(wheel.size)}</td><td className="sc-muted">{wheel.source || '—'}</td><td>{when(wheel.built_at)}</td></tr>)}</tbody></table>
      </details>}
    </Block>

    <Block title="远端同步" aside={<Badge tone={remote.length ? 'ok' : 'muted'}>{remote.length ? `${remote.length} 个连接` : '无连接'}</Badge>}>
      {remote.length === 0 ? <Empty title="还没有远端连接" hint="先在“连接”页配置 pool 网关，再同步远端库。" /> : <>
        <AdminOnly title="远端库同步" hint="检查差异、同步索引与安装远端库仅管理员可用；下面是只读状态。">
        <div className="sc-inline">
          <select value={remoteId} onChange={event => { setRemoteId(event.target.value); setRemoteCheck(null); setRemoteOp(null); }}>
            <option value="">选择连接</option>
            {remote.map(item => <option key={item.profile.id} value={item.profile.id}>{item.profile.name} · {item.connected ? '已连接' : '未连接'}</option>)}
          </select>
          <button className="sc-btn" disabled={!remoteId} onClick={() => void checkRemote()}>检查差异</button>
          <button className="sc-btn" disabled={!remoteId} onClick={() => void syncRemote()}>同步索引</button>
          <button className="sc-btn sc-btn-primary" disabled={!remoteCheck || !(remoteCheck.packages || []).some(item => item.selectable !== false)} onClick={() => void installRemote()}>安装选中</button>
        </div>
        </AdminOnly>
        <ErrorNote error={remoteError} />
        {remoteOp && <div className="sc-metrics"><Badge tone={remoteOp.status === 'complete' ? 'ok' : remoteOp.status === 'failed' ? 'bad' : 'busy'}>{remoteOp.status}</Badge>
          <span>{remoteOp.phase || ''}</span><span>{remoteOp.package || ''}</span>
          {remoteOp.error && <span className="sc-error-inline">{remoteOp.error}</span>}
          <span>{remoteOp.index !== undefined ? `${remoteOp.index}/${remoteOp.total ?? '?'}` : ''}</span>
          <span>{formatBytes(remoteOp.bytes_done)}{remoteOp.bytes_total ? ` / ${formatBytes(remoteOp.bytes_total)}` : ''}</span></div>}
        {remoteCheck && <div className="sc-stack">
          {remoteCheck.error && <div className="sc-warn-box">{remoteCheck.error}</div>}
          {!remoteCheck.supported && <div className="sc-warn-box">该远端不支持库同步。</div>}
          <div className="sc-metrics"><span>本地修订 <code>{remoteCheck.local_revision || '—'}</code></span>
            <span>远端修订 <code>{remoteCheck.remote_revision || '—'}</code></span>
            <span>待装 {remoteCheck.missing_count ?? 0} · 变更 {remoteCheck.changed_count ?? 0}</span>
            {remoteCheck.build && <span>构建 {remoteCheck.build.matches ? '一致' : '不一致'}（本地 {remoteCheck.build.local} / 远端 {remoteCheck.build.remote}）</span>}</div>
          {(remoteCheck.packages || []).length === 0 ? <Empty title="没有可同步的包" /> :
            <table className="sc-table"><thead><tr><th>包</th><th>版本</th><th>远端版本</th><th>缺失</th><th>可安装</th></tr></thead>
              <tbody>{(remoteCheck.packages || []).map(item => <tr key={item.name}>
                <td><code>{item.name}</code></td><td>{item.version}</td><td>{item.remote_version || '—'}</td>
                <td>{item.missing.length}</td>
                <td>{item.selectable !== false ? <Badge tone="ok">是</Badge> : <Badge tone="warn" title={item.reason || ''}>否</Badge>}</td>
              </tr>)}</tbody></table>}
          {remoteCheck.replacement_required && <div className="sc-warn-box">远端已存在不同构建，需要替换后安装。</div>}
        </div>}
      </>}
    </Block>
  </div>;
}
