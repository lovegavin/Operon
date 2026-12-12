import {useEffect, useMemo, useState} from 'react';
import {studioApi} from '../studioApi';
import type {TreeRecord} from '../studioModel';
import {Block, Empty, ErrorNote, Field, JsonView, when} from './shared';

type Entry = {name: string; path: string; kind: 'file' | 'dir' | 'directory' | string; size?: number};

function TreeNode({entry, fingerprint, depth, query}: {entry: Entry; fingerprint: string; depth: number; query: string}) {
  const [open, setOpen] = useState(false);
  const [children, setChildren] = useState<Entry[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const [preview, setPreview] = useState<{text: string; path: string} | null>(null);
  const isDir = entry.kind === 'dir' || entry.kind === 'directory';
  const load = () => {
    if (!isDir || children) return;
    setLoading(true);
    studioApi.treeFiles(fingerprint, entry.path)
      .then(value => setChildren(value.entries || []))
      .catch(setError)
      .finally(() => setLoading(false));
  };
  const toggle = () => {
    if (!isDir) {
      studioApi.treeFile(fingerprint, entry.path).then(value => setPreview({text: value.text || '', path: value.path})).catch(setError);
      return;
    }
    setOpen(value => !value);
    load();
  };
  const visible = !query || entry.name.toLowerCase().includes(query.toLowerCase());
  const childrenVisible = children?.filter(child => !query || child.name.toLowerCase().includes(query.toLowerCase()));
  return <div className="sc-tree-node">
    {visible && <button className="sc-tree-row" style={{paddingLeft: 8 + depth * 14}} onClick={toggle}>
      <span className="sc-tree-caret">{isDir ? (open ? '▾' : '▸') : '·'}</span>
      <span>{entry.name}</span>
      {isDir ? <span className="sc-muted">{open && children ? ` (${children.length})` : ''}</span> : <span className="sc-muted">{entry.size !== undefined ? ` ${entry.size} B` : ''}</span>}
    </button>}
    {loading && <div className="sc-muted" style={{paddingLeft: 22 + depth * 14}}>载入…</div>}
    {error ? <ErrorNote error={error} /> : null}
    {open && childrenVisible && childrenVisible.map(child => <TreeNode key={child.path} entry={child} fingerprint={fingerprint} depth={depth + 1} query={query} />)}
    {preview && <div className="sc-preview">
      <div className="sc-preview-head"><code>{preview.path}</code><button className="sc-link" onClick={() => setPreview(null)}>关闭</button></div>
      <pre>{preview.text}</pre>
    </div>}
  </div>;
}

export function TreesPage() {
  const [trees, setTrees] = useState<TreeRecord[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [selected, setSelected] = useState<string>('');
  const [query, setQuery] = useState('');
  const [layout, setLayout] = useState<'left' | 'right'>('left');
  const [rotated, setRotated] = useState(false);
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [filesError, setFilesError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);

  const loadTrees = () => {
    setError(null);
    studioApi.trees().then(value => {
      setTrees(value);
      if (!selected && value.length) setSelected(value[0].tree_fp);
    }).catch(setError);
  };
  useEffect(loadTrees, []);

  const record = useMemo(() => trees.find(item => item.tree_fp === selected) || null, [trees, selected]);
  useEffect(() => {
    if (!selected) return;
    setLoading(true); setFilesError(null); setEntries(null);
    studioApi.treeFiles(selected, '')
      .then(value => setEntries((value.entries || []) as Entry[]))
      .catch(setFilesError)
      .finally(() => setLoading(false));
  }, [selected]);

  return <div className={`sc-page sc-tree-layout sc-tree-layout-${layout}`}>
    <aside className="sc-tree-list">
      <header className="sc-page-head"><div><h2>树</h2><p>文件系统树与参数面板。</p></div></header>
      <div className="sc-inline">
        <button className="sc-btn" onClick={loadTrees}>刷新</button>
        <button className="sc-btn" onClick={() => setLayout(value => value === 'left' ? 'right' : 'left')}>{layout === 'left' ? '列表在左' : '列表在右'}</button>
        <button className="sc-btn" onClick={() => setRotated(value => !value)}>{rotated ? '取消旋转' : '旋转 90°'}</button>
      </div>
      <input className="sc-search" placeholder="搜索树…" value={query} onChange={event => setQuery(event.target.value)} />
      <ErrorNote error={error} onRetry={loadTrees} />
      {trees.length === 0 ? <Empty title="还没有树" hint="构建或安装树之后，这里会显示树清单。" /> :
        <ul className="sc-object-list">{trees
          .filter(item => !query || `${item.title || ''}${item.tree_fp}`.toLowerCase().includes(query.toLowerCase()))
          .map(item => <li key={item.tree_fp}>
            <button className={`sc-object-row ${item.tree_fp === selected ? 'active' : ''}`} onClick={() => setSelected(item.tree_fp)}>
              <span><strong>{item.title || item.root || item.tree_fp}</strong><small>{item.tree_fp}</small></span>
            </button>
          </li>)}</ul>}
    </aside>

    <main className="sc-tree-detail">
      {!record ? <Empty title="选择一棵树" hint="左侧选择后查看参数与文件系统。" /> : <>
        <header className="sc-page-head"><div><h2>{record.title || record.tree_fp}</h2>
          <p><code>{record.tree_fp}</code></p></div>
        </header>
        <div className={`sc-tree-canvas ${rotated ? 'rotated' : ''}`}>
          <Block title="身份与参数">
            <div className="sc-grid">
              <Field label="指纹" mono>{record.tree_fp}</Field>
              <Field label="根目录" mono>{record.root || '—'}</Field>
              <Field label="成员" >{record.members ?? '—'}</Field>
              <Field label="更新时间">{when(record.updated_at)}</Field>
            </div>
            <Field label="参数面板"><JsonView value={record.parameters} empty="没有参数记录" /></Field>
            <Field label="元数据"><JsonView value={record.metadata} empty="没有元数据" /></Field>
          </Block>
          <Block title="文件系统" aside={<span className="sc-muted">折叠懒加载 · 单层最多 500 项</span>}>
            <input className="sc-search" placeholder="搜索当前已加载的文件…" value={query} onChange={event => setQuery(event.target.value)} />
            <ErrorNote error={filesError} onRetry={() => setSelected(record.tree_fp)} />
            {loading ? <Empty title="正在读取文件系统…" /> : entries && entries.length
              ? <div className="sc-tree">{entries.map(entry => <TreeNode key={entry.path} entry={entry} fingerprint={record.tree_fp} depth={0} query={query} />)}</div>
              : <Empty title="空目录" hint="这棵树的根目录没有可见文件。" />}
          </Block>
        </div>
      </>}
    </main>
  </div>;
}
