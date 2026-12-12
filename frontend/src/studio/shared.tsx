import {useEffect, useState, type ReactNode} from 'react';
import {ArrowClockwise, MagnifyingGlassMinus, MagnifyingGlassPlus, ArrowsOut} from '@phosphor-icons/react';

export type PageId =
  | 'plans' | 'assets' | 'capsules' | 'graphs' | 'operators' | 'libraries' | 'connections'
  | 'jobs' | 'results' | 'environments' | 'receipts' | 'templates' | 'publishing'
  | 'viewers' | 'trees' | 'examples' | 'users' | 'storage' | 'notifications'
  | 'diagnostics' | 'indexes';

export type NavigationEntry = {id: PageId; label: string; hint?: string; count?: number};

export const CORE_ENTRIES: NavigationEntry[] = [
  {id: 'plans', label: '资产计划', hint: '草稿、发布与资源链接'},
  {id: 'assets', label: '资产库', hint: '已缓存资源与索引'},
  {id: 'capsules', label: '胶囊', hint: '封装、运行、导出与接受'},
  {id: 'graphs', label: '图', hint: '当前画布与图结构'},
  {id: 'operators', label: '算子', hint: '当前算子库中的算子'},
  {id: 'libraries', label: '算子库', hint: '打包、安装与同步'},
  {id: 'connections', label: '连接', hint: '远端池与安装根'},
];

export const P0_ENTRIES: NavigationEntry[] = [
  {id: 'jobs', label: '运行 / 任务'},
  {id: 'results', label: '结果 / 产物'},
  {id: 'environments', label: '环境'},
  {id: 'receipts', label: '回执'},
  {id: 'templates', label: '参数集 / 模板'},
  {id: 'publishing', label: '发布物 / 查看器'},
  {id: 'users', label: '用户 / 角色'},
  {id: 'examples', label: '示例图'},
];

export const P1_ENTRIES: NavigationEntry[] = [
  {id: 'storage', label: '存储 / 配额'},
  {id: 'notifications', label: '通知 / 诊断'},
  {id: 'indexes', label: '索引 / 清单'},
  {id: 'trees', label: '树'},
];

export type ErrorLike = {message?: string; status?: number; detail?: unknown};

export function errorText(error: unknown): string {
  if (error instanceof Error) return error.message;
  if (typeof error === 'string') return error;
  if (error && typeof error === 'object' && 'message' in error) return String((error as ErrorLike).message);
  return '请求未完成';
}

export function errorDetails(error: unknown): string {
  if (!error || typeof error !== 'object') return '';
  const detail = (error as ErrorLike).detail;
  return detail === undefined ? '' : JSON.stringify(detail, null, 2);
}

export function formatBytes(value?: number | null): string {
  if (value === undefined || value === null || !Number.isFinite(value)) return '—';
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KiB`;
  if (value < 1024 ** 3) return `${(value / 1024 / 1024).toFixed(1)} MiB`;
  return `${(value / 1024 ** 3).toFixed(2)} GiB`;
}

export function when(value?: string | null): string {
  if (!value) return '—';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

const TONES: Record<string, string> = {
  ready: 'ok', complete: 'ok', accepted: 'ok', installed: 'ok', true: 'ok',
  running: 'busy', queued: 'busy', preparing: 'busy', uploading: 'busy',
  stale: 'warn', mismatch: 'warn', missing: 'warn', pending: 'warn', partial: 'warn',
  failed: 'bad', cancelled: 'muted', rejected: 'bad', blocked: 'bad', expired: 'bad',
};

export function toneFor(status?: string | null): string {
  if (!status) return 'muted';
  return TONES[status] || 'muted';
}

export function Badge({children, tone = 'muted', title}: {children: ReactNode; tone?: string; title?: string}) {
  return <span className={`sc-badge sc-badge-${tone}`} title={title}>{children}</span>;
}

export function StatusBadge({status, label}: {status?: string | null; label?: string}) {
  return <Badge tone={toneFor(status)}>{label || status || '未知'}</Badge>;
}

export function Block({title, aside, children, className = ''}: {
  title: string; aside?: ReactNode; children: ReactNode; className?: string;
}) {
  return <section className={`sc-block ${className}`}>
    <header className="sc-block-head"><h3>{title}</h3>{aside && <div className="sc-block-aside">{aside}</div>}</header>
    <div className="sc-block-body">{children}</div>
  </section>;
}

export function Empty({title, hint, action}: {title: string; hint?: string; action?: ReactNode}) {
  return <div className="sc-empty">
    <strong>{title}</strong>
    {hint && <p>{hint}</p>}
    {action}
  </div>;
}

export function ErrorNote({error, onRetry}: {error: unknown; onRetry?: () => void}) {
  if (!error) return null;
  const details = errorDetails(error);
  return <div className="sc-error" role="alert">
    <div className="sc-error-line"><span>!</span><strong>{errorText(error)}</strong>
      {onRetry && <button className="sc-link" onClick={onRetry}><ArrowClockwise size={14}/>重试</button>}
    </div>
    {details && <details><summary>详情</summary><pre>{details}</pre></details>}
  </div>;
}

export function JsonView({value, empty = '无数据'}: {value: unknown; empty?: string}) {
  if (value === null || value === undefined || (typeof value === 'object' && Object.keys(value as object).length === 0)) {
    return <p className="sc-muted">{empty}</p>;
  }
  return <pre className="sc-json">{JSON.stringify(value, null, 2)}</pre>;
}

export function PermissionBadge({write}: {write: boolean}) {
  return write ? <Badge tone="ok">可写</Badge> : <Badge tone="warn">只读 · 需 Studio 令牌</Badge>;
}

export function Field({label, children, mono = false}: {label: string; children: ReactNode; mono?: boolean}) {
  return <div className={`sc-field ${mono ? 'mono' : ''}`}><span>{label}</span><div>{children}</div></div>;
}

export type RelationNode = {id: string; label: string; kind?: string; state?: string};
export type RelationEdge = {from: string; to: string; label?: string};

export function RelationMap({nodes, edges, focus, onOpen}: {
  nodes: RelationNode[]; edges: RelationEdge[]; focus?: string; onOpen?: (id: string) => void;
}) {
  const [scale, setScale] = useState(1);
  const [hover, setHover] = useState<string | null>(null);
  if (nodes.length === 0) return <Empty title="还没有关系" hint="发布或接受对象后，这里会显示依赖与包含关系。" />;
  const width = 660, height = 280;
  const focusId = focus || nodes[0].id;
  const others = nodes.filter(node => node.id !== focusId);
  const positions = new Map<string, {x: number; y: number}>();
  positions.set(focusId, {x: width / 2, y: height / 2});
  const radius = Math.min(210, 110 + others.length * 12);
  others.forEach((node, index) => {
    const angle = (Math.PI * 2 * index) / Math.max(1, others.length) - Math.PI / 2;
    positions.set(node.id, {x: width / 2 + Math.cos(angle) * radius, y: height / 2 + Math.sin(angle) * radius});
  });
  return <div className="sc-relation">
    <div className="sc-relation-tools">
      <button className="sc-icon" title="缩小" onClick={() => setScale(value => Math.max(0.5, Number((value - 0.15).toFixed(2))))}><MagnifyingGlassMinus size={15}/></button>
      <span>{Math.round(scale * 100)}%</span>
      <button className="sc-icon" title="放大" onClick={() => setScale(value => Math.min(2, Number((value + 0.15).toFixed(2))))}><MagnifyingGlassPlus size={15}/></button>
      <button className="sc-icon" title="复位" onClick={() => setScale(1)}><ArrowsOut size={15}/></button>
      <span className="sc-muted">默认 2 层 · 只读</span>
    </div>
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="对象关系图">
      <g transform={`translate(${width / 2} ${height / 2}) scale(${scale}) translate(${-width / 2} ${-height / 2})`}>
        {edges.map((edge, index) => {
          const from = positions.get(edge.from), to = positions.get(edge.to);
          if (!from || !to) return null;
          return <g key={`${edge.from}-${edge.to}-${index}`} className="sc-edge">
            <line x1={from.x} y1={from.y} x2={to.x} y2={to.y} />
            {edge.label && <text x={(from.x + to.x) / 2} y={(from.y + to.y) / 2 - 4}>{edge.label}</text>}
          </g>;
        })}
        {nodes.map(node => {
          const point = positions.get(node.id)!;
          const active = hover === node.id || node.id === focusId;
          return <g key={node.id} className={`sc-node ${active ? 'active' : ''}`} transform={`translate(${point.x - 70} ${point.y - 20})`}
            onMouseEnter={() => setHover(node.id)} onMouseLeave={() => setHover(null)}
            onClick={() => onOpen?.(node.id)} role={onOpen ? 'button' : undefined}>
            <rect width="140" height="40" rx="8" />
            <text x="70" y="17" textAnchor="middle">{node.label.length > 14 ? `${node.label.slice(0, 13)}…` : node.label}</text>
            <text x="70" y="31" textAnchor="middle" className="kind">{node.kind || '对象'}{node.state ? ` · ${node.state}` : ''}</text>
          </g>;
        })}
      </g>
    </svg>
  </div>;
}

export function useAsync<T>(run: () => Promise<T>, deps: unknown[] = []): {
  data: T | null; error: unknown; loading: boolean; reload: () => void;
} {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [nonce, setNonce] = useState(0);
  useEffect(() => {
    let alive = true;
    setLoading(true); setError(null);
    run().then(value => { if (alive) setData(value); })
      .catch(reason => { if (alive) setError(reason); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, nonce]);
  return {data, error, loading, reload: () => setNonce(value => value + 1)};
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function rowsOf(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value) ? value.filter(isRecord) : [];
}
