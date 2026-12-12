import {useEffect, useMemo, useRef, useState} from 'react';
import {Package, Play, DownloadSimple, SealCheck, UploadSimple, Plus, ArrowClockwise, Trash, WarningCircle, CheckCircle, FolderOpen} from '@phosphor-icons/react';
import {studioApi, downloadBlob, type PlanList} from '../studioApi';
import type {CapsuleDetail, CapsuleSummary, PlanDetail, Readiness} from '../studioModel';
import {Badge, Block, Empty, ErrorNote, Field, JsonView, PermissionBadge, StatusBadge, errorText, formatBytes, useAsync, when} from './shared';
import {ADMIN_ONLY_HINT, AdminNotice, canWrite, useIdentity} from './access';

type RunResult = {job?: string; status?: string; [key: string]: unknown};

export function CapsulesPage({graph, refreshKey = 0, onChanged}: {graph?: unknown; refreshKey?: number; onChanged?: () => void}) {
  const list = useAsync(() => studioApi.capsules(), []);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<CapsuleDetail | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState('');
  const [runResult, setRunResult] = useState<RunResult | null>(null);
  const [note, setNote] = useState('');
  const [rejectReason, setRejectReason] = useState('');
  const [composeOpen, setComposeOpen] = useState(false);
  const [parameters, setParameters] = useState('{}');
  const [planChoice, setPlanChoice] = useState('');
  const [assetPlanText, setAssetPlanText] = useState('');
  const [sourcePath, setSourcePath] = useState('');
  const [assetPlan, setAssetPlan] = useState<unknown>(null);
  const [exportSize, setExportSize] = useState<number | null>(null);
  const importInput = useRef<HTMLInputElement | null>(null);
  const plans = useAsync<PlanList>(() => composeOpen ? studioApi.plans() : Promise.resolve({drafts: [], published: []}), [composeOpen]);
  const {identity, isAdmin, loading: identityLoading} = useIdentity();
  const write = canWrite(identity);

  const capsules = list.data?.capsules || [];

  useEffect(() => {
    if (!selected && capsules.length) setSelected(capsules[0].capsule_id);
  }, [capsules, selected]);

  useEffect(() => {
    if (!selected) {setDetail(null); setAssetPlan(null); return;}
    let alive = true;
    setBusy('detail'); setError(null); setRunResult(null); setExportSize(null);
    studioApi.capsule(selected).then(async value => {
      if (!alive) return;
      setDetail(value);
      try { const plan = await studioApi.capsuleAssetPlan(selected); if (alive) setAssetPlan(plan.asset_plan); } catch { if (alive) setAssetPlan(null); }
    }).catch(reason => alive && setError(reason)).finally(() => alive && setBusy(null));
    return () => {alive = false;};
  }, [selected, refreshKey]);

  const refresh = async () => { await list.reload(); if (selected) { const value = await studioApi.capsule(selected); setDetail(value); } };

  const compose = async () => {
    setBusy('compose'); setError(null);
    try {
      const parsed = JSON.parse(parameters || '{}') as Record<string, unknown>;
      let plan: unknown = null;
      if (assetPlanText.trim()) plan = JSON.parse(assetPlanText);
      else if (planChoice) plan = (await studioApi.plan(planChoice)).plan;
      if (!graph) throw new Error('当前没有可封装的图：先在画布打开或新建一个工作流。');
      const value = await studioApi.composeCapsule({graph, parameters: parsed, asset_plan: plan});
      setNotice(`已封装 ${value.capsule_id}（${value.built === false ? '内容相同，复用已有胶囊' : '新建成功'}）。`);
      setComposeOpen(false); setSelected(value.capsule_id); await list.reload(); onChanged?.();
    } catch (reason) { setError(reason); }
    finally { setBusy(null); }
  };

  const importArchive = async (file: File) => {
    setBusy('import'); setError(null);
    try {
      const value = await studioApi.importCapsule(file);
      setNotice(`已导入 ${value.capsule_id}；导入只是查看/接受，不会安装算子库。`);
      setSelected(value.capsule_id); await list.reload(); onChanged?.();
    } catch (reason) { setError(reason); }
    finally { setBusy(null); }
  };

  const run = async (execute: boolean) => {
    if (!selected) return;
    setBusy(execute ? 'run' : 'preview'); setError(null); setRunResult(null);
    try {
      const value = await studioApi.runCapsule(selected, execute);
      setRunResult(value);
      setNotice(execute ? '已提交本地运行。' : '预检通过；勾选“实际执行”才会运行。');
    } catch (reason) { setError(reason); }
    finally { setBusy(null); }
  };

  const exportCapsule = async () => {
    if (!selected) return;
    setBusy('export'); setError(null); setExportSize(null);
    try {
      const blob = await studioApi.capsuleExport(selected);
      setExportSize(blob.size);
      downloadBlob(blob, `${selected}.zip`);
      setNotice(`已导出 ${selected}.zip（${formatBytes(blob.size)}）。`);
    } catch (reason) { setError(reason); }
    finally { setBusy(null); }
  };

  const accept = async () => {
    if (!selected) return;
    setBusy('accept'); setError(null);
    try {
      const value = await studioApi.acceptCapsule(selected, note);
      setDetail(value); setNotice('已接受；身份与绑定校验通过。');
      await list.reload();
    } catch (reason) { setError(reason); try { setDetail(await studioApi.capsule(selected)); } catch { /* keep old */ } }
    finally { setBusy(null); }
  };

  const reject = async () => {
    if (!selected) return;
    setBusy('reject'); setError(null);
    try {
      const value = await studioApi.rejectCapsule(selected, rejectReason || '未说明原因');
      setDetail(value); setNotice('已拒绝该胶囊。'); await list.reload();
    } catch (reason) { setError(reason); }
    finally { setBusy(null); }
  };

  const buildFolder = async () => {
    setBusy('build'); setError(null);
    try {
      const value = await studioApi.buildCapsule(sourcePath.trim());
      setNotice(`已从目录构建 ${value.capsule_id}。`); setSelected(value.capsule_id); await list.reload();
    } catch (reason) { setError(reason); }
    finally { setBusy(null); }
  };

  const checks = detail?.checks || [];
  const failedCheck = checks.filter(check => !check.ok);
  const bindings = detail?.bindings || [];
  const acceptance = detail?.acceptance;

  return <div className="sc-page">
    <header className="sc-page-head">
      <div><h2>胶囊</h2><p>把当前图、参数和资产计划冻结成可验证、可运行、可导出的单元。</p></div>
      <div className="sc-page-actions">
        <PermissionBadge write={write}/>
        <button className="sc-button" onClick={() => setComposeOpen(value => !value)} disabled={!write}
          title={write ? '把当前图、参数与资产计划封装成胶囊' : ADMIN_ONLY_HINT}><Plus size={15}/>封装当前图</button>
        <button className="sc-button" onClick={() => importInput.current?.click()} disabled={!write}
          title={write ? '从 .zip 导入胶囊归档' : ADMIN_ONLY_HINT}><UploadSimple size={15}/>导入 .zip</button>
        <input ref={importInput} hidden type="file" accept=".zip,.capsule" onChange={event => {const file = event.target.files?.[0]; if (file) void importArchive(file); event.target.value = '';}}/>
      </div>
    </header>
    <ErrorNote error={error} onRetry={() => void refresh()}/>
    {!isAdmin && !identityLoading && <AdminNotice title="胶囊封装与审计" hint="封装、导入 .zip、接受/拒绝仅管理员可用；胶囊列表、绑定、校验与运行回执仍可只读查看，被授权胶囊可运行与导出。" />}
    {notice && <div className="sc-notice"><CheckCircle size={15}/>{notice}</div>}

    {write && composeOpen && <Block title="封装胶囊" aside={<Badge>来源：当前画布</Badge>}>
      <p className="sc-muted">胶囊 ID 由“图 + 参数 + 资产计划”内容哈希派生，因此版本 = 内容版本；同一内容重复封装会复用已有胶囊。</p>
      <div className="sc-two-col">
        <Field label="参数 JSON"><textarea className="sc-textarea mono" rows={8} value={parameters} onChange={event => setParameters(event.target.value)}/></Field>
        <div>
          <Field label="资产计划（二选一）">
            <select className="sc-input" value={planChoice} onChange={event => {setPlanChoice(event.target.value); if (event.target.value) setAssetPlanText('');}}>
              <option value="">不使用资产计划</option>
              {(plans.data?.drafts || []).map(draft => <option key={draft.draft_id} value={draft.draft_id}>{draft.title || draft.draft_id}（{draft.entries} 项）</option>)}
            </select>
          </Field>
          <Field label="或直接粘贴计划 JSON"><textarea className="sc-textarea mono" rows={6} value={assetPlanText} onChange={event => setAssetPlanText(event.target.value)} placeholder='{"plan_id":"…","entries":[…] }'/></Field>
        </div>
      </div>
      <div className="sc-action-row">
        <button className="sc-button primary" onClick={() => void compose()} disabled={busy === 'compose'}>封装胶囊</button>
        <button className="sc-button" onClick={() => setComposeOpen(false)}>取消</button>
      </div>
      <details><summary>从服务器目录构建（高级）</summary>
        <div className="sc-row-actions"><input className="sc-input grow mono" placeholder="/path/to/capsule-source（含 graph.json）" value={sourcePath} onChange={event => setSourcePath(event.target.value)}/><button className="sc-button" onClick={() => void buildFolder()} disabled={!sourcePath.trim()}>构建</button></div>
      </details>
    </Block>}

    <div className="sc-split">
      <aside className="sc-object-list">
        <div className="sc-list-head"><strong>全部胶囊</strong><Badge>{capsules.length}</Badge></div>
        {list.loading && <p className="sc-muted">载入中…</p>}
        {!list.loading && capsules.length === 0 && <Empty title="还没有胶囊" hint="封装当前图，或导入一个 .zip 胶囊归档。" action={<button className="sc-button primary" onClick={() => setComposeOpen(true)} disabled={!write} title={write ? '封装当前图' : ADMIN_ONLY_HINT}>封装当前图</button>}/>}
        {capsules.map(item => <button key={item.capsule_id} className={`sc-object-item ${selected === item.capsule_id ? 'active' : ''}`} onClick={() => setSelected(item.capsule_id)}>
          <span className="sc-object-title">{item.capsule_id}</span>
          <span className="sc-object-meta"><StatusBadge status={item.status}/><Badge>{item.steps} 步</Badge>{item.has_results && <Badge tone="ok">有结果</Badge>}</span>
          <span className="sc-muted">{formatBytes(item.size_bytes)} · {when(item.created_at)}</span>
        </button>)}
      </aside>

      <main className="sc-detail">
        {!selected && <Empty title="选择胶囊" hint="左侧选中一个胶囊查看身份链、绑定与运行记录。"/>}
        {selected && detail && <>
          <Block title="身份卡" aside={<StatusBadge status={detail.status}/>}>
            <div className="sc-identity-grid">
              <Field label="胶囊 ID" mono>{detail.capsule_id}</Field>
              <Field label="信任级别">{String(detail.identity?.trust || detail.source?.trust || '—')}</Field>
              <Field label="plan sha256" mono>{detail.plan_sha256}</Field>
              <Field label="graph 协议">{detail.graph_schema || '—'}</Field>
              <Field label="创建者">{String(detail.identity?.created_by || '—')}</Field>
              <Field label="大小">{formatBytes(detail.size_bytes)}</Field>
              <Field label="校验">{detail.verified ? '通过' : '失败'}</Field>
              <Field label="可运行">{detail.runnable ? '是' : '否'}</Field>
            </div>
            {detail.error && <p className="sc-warn">校验失败：{detail.error.code} · {detail.error.message}</p>}
          </Block>

          <div className="sc-two-col">
            <Block title="节点绑定" aside={<Badge>{bindings.length} 个节点</Badge>}>
              <p className="sc-hint">每行只有三项：算子库、库版本、算子（算子本身没有版本；版本属于库包）。</p>
              {bindings.length === 0 ? <p className="sc-muted">没有显式绑定（旧格式图）。</p> :
                <table className="sc-table"><thead><tr><th>节点</th><th>算子库</th><th>库版本</th><th>算子</th></tr></thead>
                  <tbody>{bindings.map((binding, index) => <tr key={binding.node_id || binding.step_id || index}>
                    <td className="mono">{binding.node_id || binding.step_id || '—'}</td>
                    <td>{binding.library || '—'}</td><td className="mono">{binding.library_version || '—'}</td><td>{binding.operator || '—'}</td>
                  </tr>)}</tbody></table>}
            </Block>

            <Block title="接受校验（身份链）" aside={<Badge tone={detail.status === 'accepted' ? 'ok' : 'warn'}>{detail.status}</Badge>}>
              <ul className="sc-check-list">
                {checks.map(check => <li key={String(check.name)}>
                  {check.ok ? <CheckCircle size={15} className="ok"/> : <WarningCircle size={15} className="bad"/>}
                  <strong>{String(check.name)}</strong><Badge tone={check.ok ? 'ok' : 'bad'}>{check.ok ? 'ok' : 'fail'}</Badge>
                  <span>{String(check.detail || check.message || '')}</span>
                </li>)}
                {checks.length === 0 && <li className="sc-muted">没有检查项。</li>}
              </ul>
              {failedCheck.length > 0 && <p className="sc-warn">{failedCheck.length} 项校验失败；接受会被拒绝，并写入身份链记录。</p>}
              {acceptance && <div className="sc-acceptance">
                <Badge tone={acceptance.decision === 'accepted' ? 'ok' : 'bad'}>{acceptance.decision}</Badge>
                <span>{acceptance.accepted_by || acceptance.rejected_by || '—'}</span>
                <span className="sc-muted">{acceptance.accepted_at || acceptance.rejected_at || ''}</span>
                {acceptance.note && <span>备注：{acceptance.note}</span>}
              </div>}
              <div className="sc-action-row">
                <input className="sc-input grow" placeholder="接受备注（可选）" value={note} onChange={event => setNote(event.target.value)}/>
                <button className="sc-button primary" onClick={() => void accept()} disabled={!write || busy === 'accept'} title={write ? '接受胶囊并写入身份链' : ADMIN_ONLY_HINT}><SealCheck size={15}/>接受</button>
                <button className="sc-button" onClick={() => void reject()} disabled={!write || busy === 'reject'} title={write ? '拒绝胶囊并记录原因' : ADMIN_ONLY_HINT}>拒绝</button>
              </div>
              <input className="sc-input" placeholder="拒绝原因" value={rejectReason} onChange={event => setRejectReason(event.target.value)}/>
            </Block>
          </div>

          <Block title="资产管理（计划注入结果 · 派生清单）" aside={<Badge>{assetPlan ? '已注入' : '无计划'}</Badge>}>
            {assetPlan ? <><p className="sc-hint">封装时把资产计划冻结进胶囊；运行前按该计划判就绪，不会在 UI 侧另建资产库。</p><JsonView value={assetPlan}/></> : <p className="sc-muted">该胶囊没有资产计划。</p>}
            <details><summary>派生清单（manifest）</summary><JsonView value={detail.manifest || {}}/></details>
          </Block>

          <Block title="操作块">
            <div className="sc-action-row">
              <button className="sc-button" onClick={() => void run(false)} disabled={busy === 'preview'}><Play size={15}/>预检</button>
              <button className="sc-button primary" onClick={() => void run(true)} disabled={busy === 'run' || !detail.runnable}><Play size={15}/>实际执行</button>
              <button className="sc-button" onClick={() => void exportCapsule()} disabled={busy === 'export' || !detail.verified}><DownloadSimple size={15}/>{busy === 'export' ? '导出中…' : '导出 .zip'}</button>
              <button className="sc-button" onClick={() => void refresh()}><ArrowClockwise size={15}/>刷新</button>
            </div>
            {exportSize !== null && <p className="sc-muted">最近导出 {formatBytes(exportSize)}。</p>}
            {!detail.runnable && <p className="sc-warn">不可运行：先处理校验失败项或安装缺失算子库。</p>}
            {runResult && <div className="sc-run-result"><div className="sc-list-head"><strong>运行回执</strong><Badge tone="ok">{runResult.status || '已提交'}</Badge></div><JsonView value={runResult}/></div>}
          </Block>
        </>}
        {selected && !detail && busy === 'detail' && <p className="sc-muted">载入胶囊…</p>}
      </main>
    </div>
  </div>;
}
