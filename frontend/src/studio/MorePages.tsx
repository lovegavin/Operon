import {useCallback, useEffect, useMemo, useState} from 'react';
import type {ReactNode} from 'react';
import type {Graph, Operator} from '../types';
import {api} from '../api';
import {studioApi} from '../studioApi';
import type {CapsuleDetail, CapsuleSummary, LibraryStateView} from '../studioModel';
import {Badge, Block, Empty, ErrorNote, Field, formatBytes, JsonView, RelationMap, StatusBadge, when} from './shared';
import {AdminNotice, AdminOnly, useIdentity} from './access';

function PageHead({title, hint, actions}: {title: string; hint: string; actions?: ReactNode}) {
  return <header className="sc-page-head"><div><h2>{title}</h2><p>{hint}</p></div>{actions && <div className="sc-actions">{actions}</div>}</header>;
}

export function AssetsPage() {
  const {isAdmin, loading: identityLoading} = useIdentity();
  const [store, setStore] = useState<Awaited<ReturnType<typeof studioApi.store>> | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => {studioApi.store().then(setStore).catch(setError);}, []);
  useEffect(load, [load]);
  const entries = store?.entries || [];
  const total = entries.reduce((sum, entry) => sum + (entry.size || 0), 0);
  return <div className="sc-detail-pane">
    <PageHead title="资产库" hint="后端 store 索引与缓存资源；这里只读，写入由资产计划发布或下载驱动。" actions={<button className="sc-btn" onClick={load}>刷新</button>}/>
    <ErrorNote error={error} onRetry={load}/>
    {!isAdmin && !identityLoading && <AdminNotice title="资产安装 / 下载 / 发布" hint="资产安装、下载、发布与 link 写操作仅管理员可用；本页只读展示已缓存资源与索引。" />}
    <Block title="身份">
      <div className="sc-grid"><Field label="store 根目录" mono>{store?.root || '—'}</Field>
        <Field label="条目数">{entries.length}</Field><Field label="占用">{formatBytes(total)}</Field>
        <Field label="索引状态">{store ? '已读取' : '载入中'}</Field></div>
    </Block>
    <Block title="缓存资源" aside={<span className="sc-muted">只读 · 由资产计划下载产生</span>}>
      {entries.length === 0 ? <Empty title="store 为空" hint="先在资产计划页 dry-run 并发布，再运行需要这些资源的作业。"/> :
        <table className="sc-table"><thead><tr><th>键</th><th>类型</th><th>大小</th><th>路径</th><th>更新时间</th></tr></thead><tbody>
          {entries.map(entry => <tr key={entry.key}><td><code>{entry.key}</code></td><td>{entry.kind || '—'}</td>
            <td>{formatBytes(entry.size)}</td><td className="sc-wrap"><code>{entry.path || '—'}</code></td><td>{when(entry.last_used_at)}</td></tr>)}
        </tbody></table>}
    </Block>
    <Block title="状态与下一步">
      <p className="sc-muted">资产库只展示后端已有内容；没有单独的“上传到资产库”接口。缓存缺失时请回到资产计划页运行 dry-run，按回执重选下载地址后发布。</p>
    </Block>
  </div>;
}

export function ReceiptsPage() {
  const [capsules, setCapsules] = useState<CapsuleSummary[]>([]);
  const [details, setDetails] = useState<Record<string, CapsuleDetail>>({});
  const [selected, setSelected] = useState<string>('');
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(async () => {
    try {
      const value = await studioApi.capsules();
      const list = value.capsules || [];
      setCapsules(list);
      const first = list.slice(0, 12);
      const loaded = await Promise.all(first.map(item => studioApi.capsule(item.capsule_id).catch(() => null)));
      const map: Record<string, CapsuleDetail> = {};
      loaded.forEach((detail, index) => {if (detail) map[first[index].capsule_id] = detail;});
      setDetails(map);
      setSelected(current => current || first[0]?.capsule_id || '');
    } catch (reason) {setError(reason);}
  }, []);
  useEffect(() => {void load();}, [load]);
  const detail = selected ? details[selected] : null;
  const acceptance = detail?.acceptance;
  return <div className="sc-split">
    <aside className="sc-list"><PageHead title="回执" hint="胶囊接受/拒绝的身份链与时间。"/>
      <div className="sc-inline"><button className="sc-btn" onClick={() => void load()}>刷新</button><span className="sc-muted">{capsules.length} 个胶囊</span></div>
      <ErrorNote error={error} onRetry={load}/>
      {capsules.length === 0 ? <Empty title="暂无回执" hint="胶囊被接受或拒绝后，回执会出现在这里。"/> :
        <ul className="sc-object-list">{capsules.map(item => <li key={item.capsule_id}>
          <button className={`sc-object-row ${selected === item.capsule_id ? 'active' : ''}`} onClick={() => setSelected(item.capsule_id)}>
            <span><strong>{item.capsule_id}</strong><small>{details[item.capsule_id]?.acceptance?.decision || item.status || '未判定'}</small></span>
            <StatusBadge status={details[item.capsule_id]?.acceptance?.decision || item.status || 'pending'}/>
          </button></li>)}</ul>}
    </aside>
    <main className="sc-detail-pane">{!detail ? <Empty title="选择回执" hint="接受/拒绝记录来自胶囊详情，最多预取 12 条。"/> : <>
      <PageHead title={`回执 · ${detail.capsule_id}`} hint="身份链校验结果只读展示。"/>
      <Block title="判定">
        <div className="sc-grid"><Field label="决定">{acceptance?.decision || '未判定'}</Field>
          <Field label="接受人">{acceptance?.accepted_by || acceptance?.rejected_by || '—'}</Field>
          <Field label="时间">{when(acceptance?.accepted_at || acceptance?.rejected_at)}</Field>
          <Field label="备注">{acceptance?.note || acceptance?.reason || '—'}</Field>
          <Field label="身份验签"><Badge tone={detail.verified ? 'green' : detail.verified === false ? 'red' : 'neutral'}>{detail.verified ? '通过' : detail.verified === false ? '未通过' : '未提供'}</Badge></Field>
          <Field label="可运行"><Badge tone={detail.runnable ? 'green' : 'neutral'}>{detail.runnable ? '是' : '否'}</Badge></Field></div>
      </Block>
      <Block title="校验检查">{detail.checks?.length ? <ul className="sc-lines">{detail.checks.map((check, index) => <li key={index}>
        <StatusBadge status={check.ok ? 'ready' : 'failed'}/><strong>{check.name || '检查'}</strong><span>{check.message || ''}</span></li>)}</ul> : <p className="sc-muted">没有检查记录。</p>}
      </Block>
      {detail.error && <ErrorNote error={detail.error.message || detail.error.code}/>}
    </>}</main>
  </div>;
}

export function TemplatesPage() {
  const [workflows, setWorkflows] = useState<Awaited<ReturnType<typeof api.workflows>>>([]);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => {api.workflows().then(setWorkflows).catch(setError);}, []);
  useEffect(load, [load]);
  return <div className="sc-detail-pane"><PageHead title="参数集 / 模板" hint="已保存工作流只读列表；执行值保存在各自 JSON 中。" actions={<button className="sc-btn" onClick={load}>刷新</button>}/>
    <ErrorNote error={error} onRetry={load}/>
    {workflows.length === 0 ? <Empty title="暂无模板" hint="在画布保存工作流后，会出现在这里。"/> :
      <table className="sc-table"><thead><tr><th>ID</th><th>版本</th><th>更新时间</th><th>节点</th></tr></thead><tbody>
        {workflows.map(item => <tr key={item.id}><td><code>{item.id}</code></td>
          <td>{item.version ?? '—'}</td><td>{when(item.updated_at)}</td><td>{item.nodes ?? '—'}</td></tr>)}
      </tbody></table>}
    <p className="sc-muted">只读：模板编辑在画布中进行；此页不提供静默覆盖。</p>
  </div>;
}

export function UsersPage() {
  const {identity, isAdmin, loading, error, refresh} = useIdentity();
  return <div className="sc-detail-pane"><PageHead title="用户 / 角色" hint="Studio 令牌或 agent 身份及写权限。" actions={<button className="sc-btn" onClick={refresh}>刷新</button>}/>
    <ErrorNote error={error} onRetry={refresh}/>
    {!isAdmin && !loading && <AdminNotice title="账号管理" hint="创建、禁用、删除账号与修改角色仅管理员可用；后端目前未提供管理接口，下面是只读身份视图。" />}
    {loading ? <Empty title="读取身份…" hint="缺少令牌时只能读取。"/> : !identity ? <Empty title="无法读取身份" hint="未认证或缺少 Studio 令牌。"/> : <>
      <Block title="身份">
        <div className="sc-grid"><Field label="Actor" mono>{identity.actor || '匿名'}</Field>
          <Field label="已认证">{identity.authenticated ? '是' : '否'}</Field><Field label="角色">{identity.role || '—'}</Field>
          <Field label="写权限"><Badge tone={identity.capabilities?.write_plans ? 'green' : 'neutral'}>{identity.capabilities?.write_plans ? '资产计划可写' : '只读'}</Badge></Field></div>
      </Block>
      <Block title="能力"><JsonView value={identity.capabilities || {}} empty="没有能力声明"/></Block>
      <p className="sc-muted">{isAdmin
        ? '管理员身份；账号增删改需要后端管理接口，当前 UI 不伪造这些操作。'
        : '只读：角色来自 Studio 令牌/agent 身份，账号管理仅管理员可用。'}</p>
    </>}
  </div>;
}

export function StoragePage() {
  const {isAdmin, loading: identityLoading} = useIdentity();
  const [store, setStore] = useState<Awaited<ReturnType<typeof studioApi.store>> | null>(null);
  const [diagnostics, setDiagnostics] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => Promise.all([studioApi.store(), studioApi.diagnostics()])
    .then(([value, diag]) => {setStore(value); setDiagnostics(diag);}).catch(setError), []);
  useEffect(() => {void load();}, [load]);
  const used = (store?.entries || []).reduce((sum, entry) => sum + (entry.size || 0), 0);
  return <div className="sc-detail-pane"><PageHead title="存储 / 配额" hint="store 占用与路径；后端未提供配额上限接口。" actions={<button className="sc-btn" onClick={() => void load()}>刷新</button>}/>
    <ErrorNote error={error} onRetry={load}/>
    {!isAdmin && !identityLoading && <AdminNotice title="存储管理" hint="释放空间、清理缓存与配额调整仅管理员可用；本页只读展示占用与诊断路径。" />}
    <Block title="占用"><div className="sc-grid"><Field label="store 根目录" mono>{store?.root || '—'}</Field>
      <Field label="已用">{formatBytes(used)}</Field><Field label="配额">未提供接口</Field>
      <Field label="条目">{store?.entries?.length ?? 0}</Field></div>
      <p className="sc-warn-box">缺口：没有配额/清理 API；此页只做观测，不提供“释放空间”按钮，避免伪造能力。</p>
    </Block>
    <Block title="诊断路径"><JsonView value={(diagnostics?.paths as Record<string, unknown>) || diagnostics || {}} empty="没有诊断数据"/></Block>
  </div>;
}

export function DiagnosticsPage() {
  const {isAdmin, loading: identityLoading} = useIdentity();
  const [data, setData] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => {studioApi.diagnostics().then(setData).catch(setError);}, []);
  useEffect(load, [load]);
  return <div className="sc-detail-pane"><PageHead title="诊断 / 通知" hint="服务路径、存储与会话诊断；后端无通知接口。" actions={<button className="sc-btn" onClick={load}>刷新</button>}/>
    <ErrorNote error={error} onRetry={load}/>
    {!isAdmin && !identityLoading && <AdminNotice title="服务与日志" hint="服务/端口修改与日志清理仅管理员可用；本页只读展示诊断信息。" />}
    {!data ? <Empty title="读取诊断…" hint="需要 Studio 后端在线。"/> : <>
      <Block title="服务"><JsonView value={data}/></Block>
      <p className="sc-muted">缺口：没有通知中心与订阅 API，本页只提供诊断信息。</p>
    </>}
  </div>;
}

export function IndexesPage() {
  const [objects, setObjects] = useState<Awaited<ReturnType<typeof studioApi.objects>> | null>(null);
  const [store, setStore] = useState<Awaited<ReturnType<typeof studioApi.store>> | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => Promise.all([studioApi.objects(), studioApi.store()])
    .then(([value, st]) => {setObjects(value); setStore(st);}).catch(setError), []);
  useEffect(() => {void load();}, [load]);
  const counts = objects?.counts || {};
  return <div className="sc-detail-pane"><PageHead title="索引 / 清单" hint="后端对象索引与 store 索引计数。" actions={<button className="sc-btn" onClick={() => void load()}>刷新</button>}/>
    <ErrorNote error={error} onRetry={load}/>
    <Block title="对象索引">{Object.keys(counts).length === 0 ? <Empty title="没有对象索引" hint="后端未返回 counts。"/> :
      <table className="sc-table"><thead><tr><th>类型</th><th>数量</th></tr></thead><tbody>
        {Object.entries(counts).map(([kind, count]) => <tr key={kind}><td>{kind}</td><td>{count}</td></tr>)}</tbody></table>}
    </Block>
    <Block title="store 索引"><div className="sc-grid"><Field label="根目录" mono>{store?.root || '—'}</Field><Field label="条目">{store?.entries?.length ?? 0}</Field></div></Block>
  </div>;
}

export function ConnectionsPage() {
  const [remotes, setRemotes] = useState<Awaited<ReturnType<typeof api.remoteStatus>>>([]);
  const [library, setLibrary] = useState<LibraryStateView | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => Promise.all([api.remoteStatus(), studioApi.libraryState()])
    .then(([value, state]) => {setRemotes(value); setLibrary(state);}).catch(setError), []);
  const [busy, setBusy] = useState<string | null>(null);
  const {isAdmin, loading: identityLoading} = useIdentity();
  useEffect(() => {void load();}, [load]);
  const toggle = async (remote: Awaited<ReturnType<typeof api.remoteStatus>>[number]) => {
    const id = remote.profile.id;
    if (!id) {setError(new Error('该 profile 缺少 id，无法连接。')); return;}
    setBusy(id); setError(null);
    try {
      if (remote.connected) await api.disconnectRemote(id);
      else await api.connectRemote(id, {});
      await load();
    } catch (reason) {setError(reason);}
    finally {setBusy(null);}
  };
  return <div className="sc-detail-pane"><PageHead title="连接" hint="pool 网关 / 远端 profile 与安装根。" actions={<button className="sc-btn" onClick={() => void load()}>刷新</button>}/>
    <ErrorNote error={error} onRetry={load}/>
    {!isAdmin && !identityLoading && <AdminNotice title="远端授权" hint="连接/断开远端（添加、授权、吊销）仅管理员可用；下面是只读连接状态。" />}
    <Block title="安装根"><div className="sc-grid"><Field label="库根目录" mono>{library?.root || '—'}</Field>
      <Field label="远端同步时间">{when(library?.synced_at)}</Field><Field label="已安装库">{library?.libraries?.length ?? library?.packages?.length ?? '—'}</Field></div></Block>
    <Block title="远端 profile" aside={<span className="sc-muted">连接 / 断开即 pool 侧 SSH 会话</span>}>
      {remotes.length === 0 ? <Empty title="未配置远端" hint="在画布远程面板配置 SSH profile 后再回来查看。"/> :
        <table className="sc-table"><thead><tr><th>名称</th><th>主机</th><th>状态</th><th>操作</th></tr></thead><tbody>
          {remotes.map(remote => <tr key={remote.profile.id}><td>{remote.profile.name || remote.profile.id}</td><td><code>{remote.profile.host}</code></td>
            <td><Badge tone={remote.connected ? 'green' : 'neutral'}>{remote.connected ? '已连接' : '未连接'}</Badge></td>
            <td><button className="sc-btn" disabled={busy === remote.profile.id || !isAdmin}
              title={isAdmin ? (remote.connected ? '断开远端连接' : '连接远端') : '仅管理员可连接 / 断开远端'}
              onClick={() => void toggle(remote)}>
              {busy === remote.profile.id ? '处理中…' : remote.connected ? '断开' : '连接'}</button></td></tr>)}
        </tbody></table>}
      <p className="sc-muted">密码类 profile 若提示需要口令，请到画布远程面板输入；密钥登录在本页直接连接。</p>
    </Block>
  </div>;
}

export function OperatorsPage() {
  const [operators, setOperators] = useState<Awaited<ReturnType<typeof studioApi.operators>>>([]);
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState(''); 
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => {studioApi.operators().then(setOperators).catch(setError);}, []);
  useEffect(load, [load]);
  const filtered = useMemo(() => operators.filter(op => !query.trim() ||
    `${op.name} ${op.title || ''} ${op.library || ''}`.toLowerCase().includes(query.toLowerCase())), [operators, query]);
  const operator = operators.find(op => op.name === selected) || filtered[0] || null;
  return <div className="sc-split">
    <aside className="sc-list"><PageHead title="算子" hint="12 列绑定身份：库名/库版本/算子名，无算子版本。"/>
      <input className="sc-search" placeholder="搜索算子 / 库" value={query} onChange={event => setQuery(event.target.value)}/>
      <ErrorNote error={error} onRetry={load}/>
      {filtered.length === 0 ? <Empty title="没有匹配算子" hint="清空搜索词或刷新目录。"/> :
        <ul className="sc-object-list">{filtered.slice(0, 200).map(op => <li key={`${op.library}/${op.name}`}>
          <button className={`sc-object-row ${operator?.name === op.name ? 'active' : ''}`} onClick={() => setSelected(op.name)}>
            <span><strong>{op.title || op.name}</strong><small>{op.library || '未知库'} · {op.library_version || '—'}</small></span></button>
        </li>)}</ul>}
    </aside>
    <main className="sc-detail-pane">{!operator ? <Empty title="选择一个算子" hint="右侧显示参数与接口。"/> : <>
      <PageHead title={operator.title || operator.name} hint={`${operator.library || '未知库'} · ${operator.library_version || '—'}`}/>
      <Block title="绑定检查器（三行）"><div className="sc-binding">
        <div><span>算子库名</span><code>{operator.library || '—'}</code></div>
        <div><span>库版本</span><code>{operator.library_version || '—'}</code></div>
        <div><span>算子名</span><code>{operator.name}</code></div>
      </div><p className="sc-muted">算子本身无版本；版本在所属库/包上。同库同版本重名由后端拒绝。</p></Block>
      <Block title="接口"><div className="sc-grid"><Field label="输入">{operator.inputs?.join('、') || '—'}</Field><Field label="输出">{operator.outputs?.join('、') || '—'}</Field>
        <Field label="分类">{operator.category || '—'}</Field><Field label="描述">{operator.description || '—'}</Field></div></Block>
      <Block title="参数"><JsonView value={operator.parameters} empty="没有参数声明"/></Block>
    </>}</main>
  </div>;
}

export function GraphPage({graph, onBack}: {graph: Graph; onBack: () => void}) {
  const nodes = (graph.nodes || []) as unknown as Record<string, unknown>[];
  const edges = (graph.edges || []) as unknown as {source?: string; target?: string}[];
  const [selectedId, setSelectedId] = useState('');
  const node = nodes.find(item => String(item.id) === selectedId) || null;
  const nodeId = (item: Record<string, unknown>) => String(item.id ?? '');
  const label = (item: Record<string, unknown>) => String(item.title || item.name || item.operator || item.id || '节点');
  const mapNodes = nodes.map(item => ({id: nodeId(item), label: label(item), kind: String(item.kind || 'step')}));
  const mapEdges = edges.map(edge => ({from: String(edge.source || ''), to: String(edge.target || ''), label: '数据'}))
    .filter(edge => mapNodes.some(item => item.id === edge.from) && mapNodes.some(item => item.id === edge.to));
  return <div className="sc-detail-pane">
    <PageHead title="图" hint="协议 operonsi.graph/1；节点绑定按库名/库版本/算子名显示。" actions={<button className="sc-btn" onClick={onBack}>在画布中编辑</button>}/>
    <div className="sc-metrics"><div><strong>{nodes.length}</strong><span>节点</span></div><div><strong>{edges.length}</strong><span>边</span></div>
      <div><strong>{nodes.filter(item => item.kind === 'route').length}</strong><span>路线节点（已停用）</span></div></div>
    <Block title="节点绑定" aside={<span className="sc-muted">点击行查看三行检查器</span>}>
      {nodes.length === 0 ? <Empty title="当前图为空" hint="返回画布添加算子或打开示例图。"/> :
        <table className="sc-table"><thead><tr><th>节点</th><th>类型</th><th>算子库</th><th>库版本</th><th>算子</th></tr></thead><tbody>
          {nodes.map(item => <tr key={nodeId(item)} className={selectedId === nodeId(item) ? 'selected' : ''} onClick={() => setSelectedId(nodeId(item))}>
            <td>{label(item)}</td><td>{String(item.kind || 'step')}</td><td><code>{String(item.library || '—')}</code></td>
            <td><code>{String(item.library_version || '—')}</code></td><td><code>{String(item.operator || '—')}</code></td></tr>)}
        </tbody></table>}
    </Block>
    {node && <Block title="节点检查器">
      <div className="sc-binding"><div><span>算子库名</span><code>{String(node.library || '—')}</code></div>
        <div><span>库版本</span><code>{String(node.library_version || '—')}</code></div><div><span>算子名</span><code>{String(node.operator || '—')}</code></div></div>
      <p className="sc-muted">只显示三项；没有算子版本。缺失绑定时以“—”表示。</p>
    </Block>}
    <Block title="对象关系（默认 2 层）"><RelationMap nodes={mapNodes} edges={mapEdges} focus={selectedId} onOpen={setSelectedId}/></Block>
    <Block title="边">{edges.length === 0 ? <p className="sc-muted">没有边。</p> : <ul className="sc-lines">{edges.map((edge, index) => <li key={index}>
      <code>{String(edge.source)}</code><span>→</span><code>{String(edge.target)}</code></li>)}</ul>}</Block>
  </div>;
}

export function PublishingPage() {
  const [catalog, setCatalog] = useState<Operator[]>([]);
  const [viewers, setViewers] = useState<Awaited<ReturnType<typeof studioApi.viewers>>['viewers']>([]);
  const [selected, setSelected] = useState('');
  const [query, setQuery] = useState('');
  const [code, setCode] = useState('');
  const [codeError, setCodeError] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [operatorId, setOperatorId] = useState('');
  const [title, setTitle] = useState('');
  const [category, setCategory] = useState('examples');
  const [version, setVersion] = useState('1.0.0');
  const [error, setError] = useState<unknown>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const {isAdmin, loading: identityLoading} = useIdentity();
  const load = useCallback(() => {
    Promise.all([api.catalog(), studioApi.viewers()])
      .then(([value, view]) => {
        setCatalog(value.operators || []);
        setViewers(view.viewers || []);
        setSelected(current => current || value.operators?.[0]?.id || '');
      })
      .catch(setError);
  }, []);
  useEffect(load, [load]);
  useEffect(() => {setCode(''); setCodeError('');}, [selected]);
  const groups = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const filtered = catalog.filter(item => !needle
      || `${item.title} ${item.id} ${item.library || ''}`.toLowerCase().includes(needle));
    const bucket = new Map<string, Operator[]>();
    for (const item of filtered) {
      const key = item.library || '未归属算子库';
      bucket.set(key, [...(bucket.get(key) || []), item]);
    }
    return [...bucket.entries()].sort((left, right) => left[0].localeCompare(right[0]));
  }, [catalog, query]);
  const operator = catalog.find(item => item.id === selected);
  const loadSource = async () => {
    if (!selected) return;
    setCodeError(''); setBusy(true);
    try {
      const value = await api.operatorSource(selected);
      if (!value.available || !value.code) setCodeError(value.reason || '该算子没有可读源码。');
      else setCode(value.code);
    } catch (reason) {setCodeError(String(reason));} finally {setBusy(false);}
  };
  const publish = async () => {
    if (!file) return;
    setBusy(true); setError(null); setMessage('');
    try {
      const text = await file.text();
      const inspected = await api.inspectScript({filename: file.name, code: text});
      const candidate = inspected.candidates[0];
      await api.publishScript({script: inspected.script, operator_id: operatorId || candidate?.name || file.name.replace(/\.py$/, ''),
        title: title || candidate?.name || operatorId || file.name, category: category || 'examples', version: version || undefined});
      setMessage('已通过检查并提交发布；登记成功后出现在算子目录。');
      setFile(null); setTitle(''); setOperatorId('');
      load();
    } catch (reason) {setError(reason);} finally {setBusy(false);}
  };
  return <div className="sc-detail-pane">
    <PageHead title="发布 / 查看器" hint="左库列表、中详情（参数/脚本/依赖）、右发布操作；发布物与查看器只读审查。" actions={<button className="sc-btn" onClick={load}>刷新</button>}/>
    <ErrorNote error={error} onRetry={load}/>
    {!isAdmin && !identityLoading && <AdminNotice title="发布" hint="检查并发布算子脚本仅管理员可用；算子目录、脚本与查看器仍可只读查看。" />}
    {message && <p className="sc-notice">{message}</p>}
    <div className="sc-publish-grid">
      <aside className="sc-card sc-publish-catalog">
        <div className="sc-card-head"><h3>算子库 · 算子</h3><span className="sc-muted">{catalog.length}</span></div>
        <input className="sc-input" value={query} onChange={event => setQuery(event.target.value)} placeholder="搜索标题 / ID / 库"/>
        <div className="sc-publish-scroll">
          {groups.length === 0 ? <p className="sc-muted">没有匹配的算子。</p> : groups.map(([library, items]) => (
            <details key={library} open={items.some(item => item.id === selected)}>
              <summary><strong>{library}</strong><span className="sc-muted">{items.length}</span></summary>
              <ul className="sc-lines">{items.slice(0, 80).map(item => <li key={item.id}>
                <button type="button" className={'sc-link' + (item.id === selected ? ' active' : '')} onClick={() => setSelected(item.id)}>
                  <strong>{item.title}</strong><span>{item.id}</span>
                </button></li>)}</ul>
              {items.length > 80 && <p className="sc-hint">仅显示前 80 个，用搜索缩小范围。</p>}
            </details>
          ))}
        </div>
      </aside>
      <main className="sc-detail-pane">
        {!operator ? <Empty title="选择一个算子" hint="左侧按算子库分组；搜索后可查看参数、脚本与依赖。"/> : <>
          <Block title="身份卡" aside={<StatusBadge status={operator.category}/>}>
            <dl className="sc-kv">
              <div><dt>名称</dt><dd>{operator.title}</dd></div>
              <div><dt>ID</dt><dd><code>{operator.id}</code></dd></div>
              <div><dt>算子库</dt><dd>{operator.library || '未归属'}{operator.library_version ? ` @ ${operator.library_version}` : ''}</dd></div>
              <div><dt>类别</dt><dd>{operator.category}</dd></div>
              <div><dt>输入 / 输出</dt><dd>{String(operator.inputs_arity)} → {operator.outputs.join(' / ') || '—'}</dd></div>
            </dl>
            <p className="sc-muted">{operator.description || '没有描述。'}</p>
          </Block>
          <Block title="参数" aside={<span className="sc-muted">{operator.parameters.length} 个</span>}>
            {operator.parameters.length === 0 ? <p className="sc-muted">没有参数。</p> : <table className="sc-table">
              <thead><tr><th>键</th><th>标签</th><th>类型</th><th>必填</th><th>默认值</th></tr></thead>
              <tbody>{operator.parameters.map(item => <tr key={item.key}>
                <td><code>{item.key}</code></td><td>{item.label}</td><td>{item.type}</td>
                <td>{item.required ? '是' : '否'}</td><td><code>{item.default === undefined ? '—' : JSON.stringify(item.default)}</code></td>
              </tr>)}</tbody></table>}
          </Block>
          <Block title="脚本" aside={<button className="sc-btn" disabled={busy} onClick={() => void loadSource()}>读取源码</button>}>
            {codeError ? <p className="sc-error-inline">{codeError}</p> : code ? <pre className="sc-code">{code}</pre> : <p className="sc-muted">源码按需读取，不随目录加载。</p>}
          </Block>
          <Block title="依赖 / 资产">
            <ul className="sc-lines">
              <li><strong>算子库</strong><span>{operator.library || '未归属'}{operator.library_version ? ` @ ${operator.library_version}` : ''}</span><small>发布归属以库为准；算子本身没有独立版本。</small></li>
              <li><strong>内存模式</strong><span>{operator.resources.memory_modes.join(', ') || '—'}</span><small>{operator.resources.supports_cuda ? '支持 CUDA' : 'CPU'}</small></li>
            </ul>
          </Block>
        </>}
      </main>
      <aside className="sc-detail-pane">
        <AdminOnly title="发布算子" hint="检查并发布算子脚本仅管理员可用。">
        <Block title="发布算子">
          <div className="sc-form">
            <label>算子源码（.py）<input type="file" accept=".py" onChange={event => setFile(event.target.files?.[0] || null)}/></label>
            <label>算子 ID<input value={operatorId} onChange={event => setOperatorId(event.target.value)} placeholder="默认取脚本候选名"/></label>
            <label>标题<input value={title} onChange={event => setTitle(event.target.value)} placeholder="默认取算子 ID"/></label>
            <label>类别<input value={category} onChange={event => setCategory(event.target.value)}/></label>
            <label>库版本<input value={version} onChange={event => setVersion(event.target.value)} placeholder="1.0.0"/></label>
            <button className="sc-btn primary" disabled={!file || busy} onClick={() => void publish()}>检查并发布</button>
          </div>
          <p className="sc-muted">检查通过后才登记；失败直接显示后端错误（含重名/同库同版本）。</p>
        </Block>
        </AdminOnly>
        <Block title="查看器" aside={<span className="sc-muted">{viewers.length} 个</span>}>
          {viewers.length === 0 ? <Empty title="没有查看器" hint="文档/图/资源查看器会在后端注册后出现。"/> :
            <ul className="sc-lines">{viewers.map(item => <li key={item.id}>
              <strong>{item.name}</strong><span>{item.domain} · {item.kind}</span><small>{item.available ? '可用' : item.notes || item.status}</small></li>)}</ul>}
        </Block>
      </aside>
    </div>
  </div>;
}
