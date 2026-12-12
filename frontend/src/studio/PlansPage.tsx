import {useEffect, useMemo, useRef, useState} from 'react';
import {FileArrowUp, FolderOpen, Plus, ArrowClockwise, Trash, FloppyDisk, Play, UploadSimple, CheckCircle, WarningCircle} from '@phosphor-icons/react';
import {api} from '../api';
import {studioApi, type PlanList} from '../studioApi';
import type {PlanDetail, Readiness, ResourceSource} from '../studioModel';
import {
  Badge, Block, Empty, ErrorNote, Field, JsonView, PermissionBadge, StatusBadge,
  formatBytes, useAsync, when,
} from './shared';
import {ADMIN_ONLY_HINT, AdminNotice, canWrite, useIdentity} from './access';

type Row = Record<string, unknown>;

const KIND_LABEL: Record<string, string> = {
  model: '模型', structure: '结构', database: '数据库', weights: '权重', dataset: '数据集', other: '其他',
};

function cloneEntries(detail: PlanDetail): Row[] {
  return (detail.plan.entries || []).map(entry => ({...entry, sources: (entry.sources || []).map(source => ({...source}))}));
}

function sourceLabel(source: ResourceSource): string {
  if (source.kind === 'local' || source.kind === 'file') return `本地 · ${source.mode || 'link'}`;
  if (source.kind === 'scp') return '远端 SFTP（scp）';
  return String(source.kind || source.type || '来源');
}

export function PlansPage({onChanged}: {onChanged?: () => void}) {
  const list = useAsync<PlanList>(() => studioApi.plans(), []);
  const {identity, isAdmin, loading: identityLoading} = useIdentity();
  const pool = useAsync(() => api.pool(), []);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<PlanDetail | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [title, setTitle] = useState('');
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState('');
  const [newTitle, setNewTitle] = useState('');
  const [showNew, setShowNew] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [remoteFor, setRemoteFor] = useState<string | null>(null);
  const [remoteId, setRemoteId] = useState('');
  const [remotePath, setRemotePath] = useState('');
  const [remoteEntries, setRemoteEntries] = useState<{name: string; path: string; directory: boolean}[]>([]);
  const fileInputs = useRef<Record<string, HTMLInputElement | null>>({});

  const write = canWrite(identity);
  const drafts = list.data?.drafts || [];
  const published = list.data?.published || [];

  useEffect(() => {
    if (!selected && drafts.length > 0) setSelected(drafts[0].draft_id);
  }, [drafts, selected]);

  useEffect(() => {
    if (!selected) { setDetail(null); setRows([]); return; }
    let alive = true;
    setBusy('load'); setError(null);
    studioApi.plan(selected).then(value => {
      if (!alive) return;
      setDetail(value); setRows(cloneEntries(value)); setTitle(value.draft.title || '资产计划');
      setDirty(false); setEditing(null);
    }).catch(reason => alive && setError(reason)).finally(() => alive && setBusy(null));
    return () => { alive = false; };
  }, [selected]);

  const readiness: Readiness | null = detail?.readiness || null;
  const blocked = useMemo(() => new Map((readiness?.entries || []).filter(item => item.state !== 'ready').map(item => [item.id, item])), [readiness]);
  const remoteOptions = (pool.data?.remotes || []).filter(item => item.connected);

  const patchRow = (id: string, patch: Row) => {
    setRows(current => current.map(row => row.id === id ? {...row, ...patch} : row));
    setDirty(true); setNotice('');
  };

  const setSource = (rowId: string, index: number, next: Record<string, unknown>) => {
    setRows(current => current.map(row => {
      if (row.id !== rowId) return row;
      const sources = [...(row.sources as ResourceSource[] || [])];
      sources[index] = next as ResourceSource;
      return {...row, sources};
    }));
    setDirty(true); setNotice('');
  };

  const patchSource = (rowId: string, index: number, patch: Record<string, unknown>) => {
    setRows(current => current.map(row => {
      if (row.id !== rowId) return row;
      const sources = [...(row.sources as ResourceSource[] || [])];
      sources[index] = {...sources[index], ...patch} as ResourceSource;
      return {...row, sources};
    }));
    setDirty(true);
  };

  const addSource = (rowId: string, kind: 'local' | 'scp' | 'http') => {
    setRows(current => current.map(row => row.id === rowId ? {...row, sources: [
      ...(row.sources as ResourceSource[] || []),
      kind === 'local' ? {kind, path: '', mode: 'link'} : kind === 'scp' ? {kind, url: ''} : {kind, url: ''},
    ]} : row));
    setDirty(true);
  };

  const removeSource = (rowId: string, index: number) => {
    setRows(current => current.map(row => row.id === rowId ? {...row,
      sources: (row.sources as ResourceSource[] || []).filter((_, offset) => offset !== index)} : row));
    setDirty(true);
  };

  const addEntry = () => {
    const id = window.prompt('资源 ID（稳定名称，如 model.ckpt）')?.trim();
    if (!id || rows.some(row => row.id === id)) return;
    setRows(current => [...current, {kind: 'resource', id, version: '1', platform: 'any', unpack: 'none', sources: []}]);
    setDirty(true); setEditing(id);
  };

  const removeEntry = (id: string) => {
    if (!window.confirm(`从草稿移除资源 ${id}？`)) return;
    setRows(current => current.filter(row => row.id !== id));
    setDirty(true);
  };

  const persist = async (): Promise<PlanDetail | null> => {
    if (!selected) return null;
    setBusy('save'); setError(null);
    try {
      const value = await studioApi.savePlan(selected, {title: title.trim() || '未命名资产计划', entries: rows});
      setDetail(value); setRows(cloneEntries(value)); setDirty(false); setNotice('草稿已保存。');
      await list.reload();
      return value;
    } catch (reason) { setError(reason); return null; }
    finally { setBusy(null); }
  };

  const validate = async () => {
    if (!selected) return;
    if (dirty && !(await persist())) return;
    setBusy('validate'); setError(null);
    try {
      const value = await studioApi.validatePlan(selected);
      const ready = value.readiness?.status === 'ready';
      setNotice(ready ? '判就绪通过：资源都能在资产库中找到且摘要一致。' : `检测完成：${value.readiness?.status || '未就绪'}，请按状态块处理。`);
      setDetail(current => current ? {...current, readiness: value.readiness, summary: value.summary} : current);
      await list.reload();
    } catch (reason) { setError(reason); }
    finally { setBusy(null); }
  };

  const publish = async () => {
    if (!selected) return;
    if (dirty && !(await persist())) return;
    if (!window.confirm('发布后草稿会写入插件目录，同名 plan_id 不可覆盖。确认发布？')) return;
    setBusy('publish'); setError(null);
    try {
      const value = await studioApi.publishPlan(selected);
      setNotice(`已发布 ${value.published.plan_id} → ${value.published.path}`);
      setDetail(current => current ? {...current, published: value.published, draft: value.draft} : current);
      await list.reload(); onChanged?.();
    } catch (reason) { setError(reason); }
    finally { setBusy(null); }
  };

  const create = async () => {
    setBusy('create'); setError(null);
    try {
      const value = await studioApi.createPlan(newTitle.trim() || '未命名资产计划');
      setShowNew(false); setNewTitle(''); setSelected(value.draft.draft_id);
      await list.reload(); setNotice('已创建空白草稿，先加一条资源。');
    } catch (reason) { setError(reason); }
    finally { setBusy(null); }
  };

  const chooseLocal = async (rowId: string, index: number, file: File) => {
    setBusy('upload'); setError(null);
    try {
      const uploaded = await studioApi.upload(file);
      setSource(rowId, index, {kind: 'local', path: uploaded.path, sha256: uploaded.sha256, size: uploaded.size, mode: 'link'});
      setNotice(`已上传 ${uploaded.name}（${formatBytes(uploaded.size)}），来源路径已填好。`);
      await studioApi.identity();
    } catch (reason) { setError(reason); }
    finally { setBusy(null); }
  };

  const browseRemote = async (path: string) => {
    if (!remoteId) { setError(new Error('先在连接下拉框选择一个已连接的远端。')); return; }
    setBusy('remote'); setError(null);
    try {
      const listing = await api.browseRemote(remoteId, path);
      setRemotePath(listing.path || path);
      setRemoteEntries((listing.entries || []).map(entry => ({name: entry.name, path: entry.path, directory: entry.directory})));
    } catch (reason) { setError(reason); }
    finally { setBusy(null); }
  };

  const pickRemote = (path: string) => {
    if (!remoteFor) return;
    const [rowId, indexText] = remoteFor.split('::');
    setSource(rowId, Number(indexText), {kind: 'scp', url: `${remoteOptions.find(item => item.profile.id === remoteId)?.profile.host || 'remote'}:${path}`});
    setRemoteFor(null); setNotice(`已选择远端文件 ${path}。`);
  };

  const reloadReadiness = async () => {
    if (!selected) return;
    setBusy('readiness'); setError(null);
    try {
      const value = await studioApi.plan(selected);
      setDetail(current => current ? {...current, readiness: value.readiness} : current);
      setNotice('已重新检测资产库。');
    } catch (reason) { setError(reason); }
    finally { setBusy(null); }
  };

  return <div className="sc-page">
    <header className="sc-page-head">
      <div><h2>资产计划</h2><p>草稿 → 资源与链接 → 判就绪 → 发布。列表同时显示已发布的只读计划。</p></div>
      <div className="sc-page-actions">
        <PermissionBadge write={write}/>
        <button className="sc-button" onClick={() => setShowNew(value => !value)} disabled={!write}
          title={write ? '新建一个空白资产计划草稿' : ADMIN_ONLY_HINT}><Plus size={15}/>新建草稿</button>
      </div>
    </header>
    {showNew && <div className="sc-inline-form">
      <label>标题<input value={newTitle} placeholder="例如：AlphaFold 参数资产" onChange={event => setNewTitle(event.target.value)}/></label>
      <button className="sc-button primary" disabled={busy === 'create' || !write} title={write ? '创建草稿' : ADMIN_ONLY_HINT} onClick={create}>创建</button>
      <button className="sc-button" onClick={() => setShowNew(false)}>取消</button>
    </div>}
    <ErrorNote error={error} onRetry={() => void list.reload()}/>
    {!isAdmin && !identityLoading && <AdminNotice title="资产计划写入" hint="上传、编辑链接、判就绪与发布仅管理员可用；草稿与已发布计划仍可只读查看。" />}
    {notice && <div className="sc-notice"><CheckCircle size={15}/>{notice}</div>}

    <div className="sc-plan-layout">
      <aside className="sc-plan-list">
        <div className="sc-list-head"><strong>草稿</strong><Badge>{drafts.length}</Badge></div>
        {list.loading && <p className="sc-muted">载入中…</p>}
        {!list.loading && drafts.length === 0 && <Empty title="还没有资产计划" hint="资产计划描述运行前需要哪些模型/数据，以及从哪里取得。" action={<button className="sc-button primary" onClick={() => setShowNew(true)} disabled={!write} title={write ? '新建资产计划草稿' : ADMIN_ONLY_HINT}>新建第一个草稿</button>}/>}
        {drafts.map(draft => <button key={draft.draft_id} className={`sc-plan-item ${selected === draft.draft_id ? 'active' : ''}`} onClick={() => setSelected(draft.draft_id)}>
          <span className="sc-plan-title">{draft.title || '未命名'}</span>
          <span className="sc-plan-meta"><StatusBadge status={draft.status}/><Badge>{draft.entries} 项</Badge>{draft.published && <Badge tone="ok">已发布</Badge>}</span>
          <code>{draft.plan_id || draft.draft_id}</code>
          <span className="sc-muted">{when(draft.updated_at)}</span>
        </button>)}
        <div className="sc-list-head"><strong>已发布</strong><Badge>{published.length}</Badge></div>
        {published.length === 0 && <p className="sc-muted">尚无发布记录。</p>}
        {published.map(item => <div key={item.plan_id} className="sc-plan-item readonly">
          <span className="sc-plan-title">{item.title || item.plan_id}</span>
          <span className="sc-plan-meta"><Badge tone="ok">{(item as {status?: string}).status || 'published'}</Badge><Badge>{item.entries} 项</Badge></span>
          <code>{item.plan_id}</code>
          <span className="sc-muted">{when(item.created_at)}</span>
        </div>)}
      </aside>

      <main className="sc-plan-detail">
        {!selected && <Empty title="选择左侧草稿" hint="或新建一个资产计划草稿。"/>}
        {selected && busy === 'load' && <p className="sc-muted">载入计划…</p>}
        {selected && detail && <>
          <Block title="身份卡" aside={<>{dirty && <Badge tone="warn">未保存</Badge>}{detail.draft.published && <Badge tone="ok">已发布</Badge>}</>}>
            <div className="sc-identity-grid">
              <Field label="标题"><input className="sc-input" value={title} disabled={!write} onChange={event => {setTitle(event.target.value); setDirty(true);}}/></Field>
              <Field label="plan_id" mono>{detail.plan.plan_id || detail.draft.draft_id}</Field>
              <Field label="状态"><StatusBadge status={readiness?.status || detail.summary.status}/></Field>
              <Field label="来源">{detail.plan.source?.type || '—'}{detail.plan.source?.operator ? ` · ${detail.plan.source.operator}` : ''}</Field>
              <Field label="字节总量">{formatBytes(detail.plan.bytes_total)}</Field>
              <Field label="更新">{when(detail.draft.updated_at)} · {detail.draft.updated_by || '未知'}</Field>
              {detail.draft.published && <Field label="发布回执" mono>{detail.draft.published.plan_id} → {detail.draft.published.path}</Field>}
            </div>
            <div className="sc-hint">判就绪会检查资产库索引、磁盘路径和 sha256；失败时在状态块给出下一步。owner/admin 可写，agent 只读。</div>
          </Block>

          <div className="sc-two-col">
            <Block title="资源表" aside={<div className="sc-row-actions">
              <button className="sc-button" onClick={addEntry} disabled={!write} title={write ? '添加一条资源' : ADMIN_ONLY_HINT}>添加资源</button>
              <button className="sc-button" disabled={!write || !dirty || busy === 'save'} title={write ? '保存草稿' : ADMIN_ONLY_HINT} onClick={() => void persist()}><FloppyDisk size={14}/>保存</button>
            </div>}>
              {rows.length === 0 ? <Empty title="计划里还没有资源" hint="添加一条资源，再指定本地文件、下载地址或远端 SFTP 路径。" action={<button className="sc-button primary" onClick={addEntry} disabled={!write} title={write ? '添加一条资源' : ADMIN_ONLY_HINT}>添加资源</button>}/> :
                <table className="sc-table">
                  <thead><tr><th>资源</th><th>版本</th><th>大小</th><th>来源</th><th>状态</th><th/></tr></thead>
                  <tbody>{rows.map(row => {
                    const id = String(row.id);
                    const state = blocked.get(id);
                    return <tr key={id} className={editing === id ? 'editing' : ''}>
                      <td><strong>{id}</strong><div className="sc-muted">{KIND_LABEL[String(row.kind)] || String(row.kind)} · {String(row.platform || 'any')}</div></td>
                      <td>{String(row.version || '—')}</td>
                      <td>{formatBytes(Number(row.size) || undefined)}</td>
                      <td>{(row.sources as ResourceSource[] || []).length === 0 ? <Badge tone="warn">未声明</Badge> :
                        (row.sources as ResourceSource[]).map((source: ResourceSource, index: number) => <div key={index} className="sc-source-line"><Badge>{sourceLabel(source)}</Badge><code title={String(source.path || source.url || '')}>{String(source.path || source.url || '')}</code></div>)}</td>
                      <td>{state ? <Badge tone="bad" title={state.reason}>{state.state}</Badge> : readiness?.status === 'ready' ? <Badge tone="ok">ready</Badge> : <span className="sc-muted">未检测</span>}</td>
                      <td><div className="sc-row-actions">
                        <button className="sc-link" disabled={!write} title={write ? '编辑资源来源' : ADMIN_ONLY_HINT} onClick={() => setEditing(editing === id ? null : id)}>{editing === id ? '收起' : '编辑来源'}</button>
                        {state && <button className="sc-link" disabled={!write} title={write ? '重新选择失效资源的文件' : ADMIN_ONLY_HINT} onClick={() => {setEditing(id); setNotice(`资源 ${id} 已失效，重新选择文件后保存并再次判就绪。`);}}>重选文件</button>}
                        <button className="sc-icon" title={write ? '移除资源' : ADMIN_ONLY_HINT} onClick={() => removeEntry(id)} disabled={!write}><Trash size={14}/></button>
                      </div></td>
                    </tr>;
                  })}</tbody>
                </table>}
              {write && rows.map(row => editing === String(row.id) && <div key={`editor-${row.id}`} className="sc-entry-editor">
                <header><strong>资源 {String(row.id)} 的链接</strong><button className="sc-link" onClick={() => setEditing(null)}>完成</button></header>
                <div className="sc-identity-grid">
                  <Field label="ID"><input className="sc-input" value={String(row.id)} onChange={event => patchRow(String(row.id), {id: event.target.value})}/></Field>
                  <Field label="类型"><select className="sc-input" value={String(row.kind)} onChange={event => patchRow(String(row.id), {kind: event.target.value})}>
                      {Object.entries(KIND_LABEL).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                    </select></Field>
                  <Field label="版本"><input className="sc-input" value={String(row.version || '')} onChange={event => patchRow(String(row.id), {version: event.target.value})}/></Field>
                  <Field label="解包"><select className="sc-input" value={String(row.unpack || 'none')} onChange={event => patchRow(String(row.id), {unpack: event.target.value})}>
                    <option value="none">不展开</option><option value="zip">zip</option><option value="tar.gz">tar.gz</option>
                  </select></Field>
                  <Field label="sha256"><input className="sc-input mono" value={String(row.sha256 || '')} onChange={event => patchRow(String(row.id), {sha256: event.target.value})}/></Field>
                </div>
                <div className="sc-sources">
                  <div className="sc-list-head"><strong>来源（按顺序尝试）</strong><div className="sc-row-actions">
                    <button className="sc-button" onClick={() => addSource(String(row.id), 'local')}>+ 本地</button>
                    <button className="sc-button" onClick={() => addSource(String(row.id), 'scp')}>+ 远端</button>
                    <button className="sc-button" onClick={() => addSource(String(row.id), 'http')}>+ 下载地址</button>
                  </div></div>
                  {(row.sources as ResourceSource[] || []).length === 0 && <p className="sc-warn">尚未声明来源：运行前会报“未声明”。添加本地文件、下载地址或 SFTP 路径。</p>}
                  {(row.sources as ResourceSource[] || []).map((source, index) => <div className="sc-source-row" key={index}>
                    <select className="sc-input" value={String(source.kind || 'local')} onChange={event => {
                        const next = event.target.value;
                        setSource(String(row.id), index, next === 'local' ? {kind: 'local', path: '', mode: 'link'}
                          : next === 'http' ? {kind: 'http', url: ''} : {kind: 'scp', url: ''});
                      }}>
                      <option value="local">本地文件</option><option value="scp">远端 SFTP（scp）</option><option value="http">HTTP 下载</option>
                    </select>
                    {source.kind === 'http'
                      ? <input className="sc-input grow" placeholder="https://…" value={String(source.url || '')} onChange={event => patchSource(String(row.id), index, {url: event.target.value})}/>
                      : <input className="sc-input grow mono" placeholder={source.kind === 'scp' ? 'host:/data/models/…' : '/absolute/path/to/file'} value={String(source.kind === 'scp' ? source.url || '' : source.path || '')} onChange={event => patchSource(String(row.id), index, source.kind === 'scp' ? {url: event.target.value} : {path: event.target.value})}/>}
                    {source.kind === 'local' && <>
                      <select className="sc-input" value={String(source.mode || 'link')} onChange={event => patchSource(String(row.id), index, {mode: event.target.value})}>
                        <option value="link">链接</option><option value="copy">复制</option>
                      </select>
                      <input ref={element => {fileInputs.current[`${row.id}::${index}`] = element;}} type="file" hidden
                        onChange={event => {const file = event.target.files?.[0]; if (file) void chooseLocal(String(row.id), index, file); event.target.value = '';}}/>
                      <button className="sc-button" onClick={() => fileInputs.current[`${row.id}::${index}`]?.click()}><FileArrowUp size={14}/>选择文件</button>
                    </>}
                    {source.kind === 'scp' && <button className="sc-button" onClick={() => {setRemoteFor(`${row.id}::${index}`); void browseRemote(remotePath || '/');}}><FolderOpen size={14}/>浏览远端</button>}
                    <button className="sc-icon" title={write ? '移除来源' : ADMIN_ONLY_HINT} disabled={!write} onClick={() => removeSource(String(row.id), index)}><Trash size={14}/></button>
                  </div>)}
                </div>
              </div>)}
            </Block>

            <Block title="依赖表" aside={<Badge>只读</Badge>}>
              {rows.filter(row => Array.isArray(row.requires) && (row.requires as unknown[]).length > 0).length === 0
                ? <p className="sc-muted">该计划没有声明资源依赖。</p>
                : <table className="sc-table"><thead><tr><th>资源</th><th>依赖</th></tr></thead><tbody>
                  {rows.filter(row => Array.isArray(row.requires) && (row.requires as unknown[]).length > 0).map(row =>
                    <tr key={String(row.id)}><td>{String(row.id)}</td><td>{(row.requires as string[]).map(item => <Badge key={item}>{item}</Badge>)}</td></tr>)}
                </tbody></table>}
              <h4>原始计划 JSON</h4>
              <JsonView value={detail.plan}/>
            </Block>
          </div>

          <Block title="状态块" aside={<button className="sc-button" onClick={() => void reloadReadiness()} disabled={busy === 'readiness'}><ArrowClockwise size={14}/>重新检测</button>}>
            <div className="sc-status-line">
              <StatusBadge status={readiness?.status || 'draft'}/>
              <span>{readiness?.status === 'ready' ? '判就绪通过，可以发布。' : readiness?.hint || '尚未判就绪；先保存并运行 dry-run。'}</span>
              {readiness?.store && <code title="资产库根目录">{readiness.store}</code>}
            </div>
            {(readiness?.entries || []).length > 0 && <ul className="sc-check-list">
              {(readiness?.entries || []).map(item => <li key={item.id}>
                {item.state === 'ready' ? <CheckCircle size={15} className="ok"/> : <WarningCircle size={15} className="bad"/>}
                <strong>{item.id}</strong><Badge tone={item.state === 'ready' ? 'ok' : 'bad'}>{item.state}</Badge>
                <span>{item.reason || item.path || '已就绪'}</span>
                {item.state !== 'ready' && <button className="sc-link" onClick={() => setEditing(item.id)}>去重选</button>}
              </li>)}
            </ul>}
            {readiness?.status === 'transport_unavailable' && <p className="sc-warn">该计划只提供 rsync/scp/git 地址；Studio 不会假装能在本机安装。请改成 HTTP 或本地文件。</p>}
            {readiness?.status === 'plan_unavailable' && <p className="sc-warn">{readiness.message}</p>}
          </Block>

          <Block title="操作块" aside={<Badge tone={write ? 'ok' : 'warn'}>{write ? `${detail.capabilities.actor || 'owner'} 可写` : '只读'}</Badge>}>
            <div className="sc-action-row">
              <button className="sc-button" onClick={() => void persist()} disabled={!write || busy === 'save'} title={write ? '保存草稿' : ADMIN_ONLY_HINT}><FloppyDisk size={15}/>{busy === 'save' ? '保存中…' : '保存草稿'}</button>
              <button className="sc-button" onClick={() => void validate()} disabled={!write || busy === 'validate'} title={write ? '运行 dry-run 判就绪' : ADMIN_ONLY_HINT}><Play size={15}/>dry-run 判就绪</button>
              <button className="sc-button primary" onClick={() => void publish()} disabled={!write || busy === 'publish' || readiness?.status !== 'ready'} title={write ? '发布资产计划' : ADMIN_ONLY_HINT}><UploadSimple size={15}/>发布计划</button>
              {readiness?.status !== 'ready' && <span className="sc-muted">发布按钮需要先通过 dry-run。</span>}
            </div>
            <p className="sc-muted">发布写入插件目录的资产计划目录；已发布计划在左侧只读列出，不可原位编辑。失效重选：按状态块“去重选”替换本地文件或远端路径后重新 dry-run。</p>
          </Block>
        </>}
      </main>
    </div>

    {remoteFor && <div className="sc-drawer">
      <header><strong>远端 SFTP 浏览</strong><button className="sc-link" onClick={() => setRemoteFor(null)}>关闭</button></header>
      <div className="sc-row-actions">
        <select className="sc-input" value={remoteId} onChange={event => {setRemoteId(event.target.value); setRemoteEntries([]);}}>
          <option value="">选择已连接远端</option>
          {remoteOptions.map((remote, index) => <option key={remote.profile.id} value={remote.profile.id}>{remote.profile.name} · {remote.profile.host}</option>)}
        </select>
        <input className="sc-input mono grow" value={remotePath} onChange={event => setRemotePath(event.target.value)} placeholder="/data"/>
        <button className="sc-button" onClick={() => void browseRemote(remotePath)}><FolderOpen size={14}/>浏览</button>
      </div>
      {remoteOptions.length === 0 && <p className="sc-warn">没有已连接的远端。先在“连接”页连接池。</p>}
      <div className="sc-remote-list">
        <button className="sc-link" onClick={() => void browseRemote(remotePath.replace(/\/[^/]+\/?$/, '') || '/')}>.. 上一级</button>
        {remoteEntries.map(entry => <button key={entry.path} className={`sc-remote-entry ${entry.directory ? 'dir' : ''}`}
          onClick={() => entry.directory ? void browseRemote(entry.path) : pickRemote(entry.path)}>
          {entry.directory ? <FolderOpen size={14}/> : <FileArrowUp size={14}/>}{entry.name}
        </button>)}
      </div>
    </div>}
  </div>;
}
