import {useEffect, useState} from 'react';
import {MagnifyingGlass, Package} from '@phosphor-icons/react';
import {catalogue, type CatalogRow, type CatalogView} from './updateClient';
import {t} from './i18n';

/**
 * Search the published operator-library catalogue on GitHub and install one
 * with a click. The list always explains where it came from (live, cache or
 * offline) and every action ends in a visible sentence.
 */
export function LibraryCatalog({onInstalled}: {onInstalled?: () => Promise<void> | void}) {
  const [query, setQuery] = useState('');
  const [rows, setRows] = useState<CatalogRow[]>([]);
  const [view, setView] = useState<CatalogView | null>(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(true);

  async function load(term: string, refresh = false) {
    setLoading(true);
    setError('');
    try {
      const next = await catalogue.list(term, {refresh, compatible: false});
      setRows(next.libraries || []);
      setView(next);
      if (next.message) setNotice(next.message);
      else setNotice(next.count ? '' : t('目录中没有匹配的算子库。'));
    } catch (failure) {
      setError((failure as Error).message || t('读取算子库目录未完成。'));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load('');
  }, []);

  async function install(row: CatalogRow) {
    setBusy(row.name);
    setError('');
    setNotice(t('正在安装 {name}…', {name: row.display_name || row.name}));
    try {
      const receipt = await catalogue.install(row.name);
      const done = receipt.message || t('已安装算子库 {name}（v{version}）。', {
        name: row.display_name || row.name, version: receipt.library_version || row.library_version,
      });
      await load(query);
      if (onInstalled) await onInstalled();
      // Load clears the notice, so the install receipt is written last.
      setNotice(done);
    } catch (failure) {
      setError((failure as Error).message || t('安装算子库未完成，请重试。'));
    } finally {
      setBusy('');
    }
  }

  return <section className="operator-install-card">
    <div className="operator-install-heading">
      <span><Package size={24}/></span>
      <div><h3>{t('在线算子库目录')}</h3><code>github.com/lovegavin/OperonSI</code></div>
    </div>
    <div className="catalog-search">
      <input aria-label={t('搜索算子库')} value={query}
        placeholder={t('搜索算子库：名称、标签或关键词')}
        onChange={event => setQuery(event.target.value)}
        onKeyDown={event => {
          if (event.key === 'Enter') void load(query, true);
        }}/>
      <button className="subtle-button" disabled={!!busy} onClick={() => void load(query, true)}>
        <MagnifyingGlass size={16}/>{t('搜索')}
      </button>
    </div>
    {view?.stale ? <p className="operator-install-note">{t('当前展示缓存的目录，可能不是最新。')}</p> : null}
    {loading ? <p className="operator-install-note">{t('正在读取算子库目录…')}</p> : null}
    {notice ? <p className="operator-install-note" role="status">{notice}</p> : null}
    {error ? <p className="operator-install-error" role="alert">{error}</p> : null}
    <div className="saved-operator-routes">
      <div className="add-route-list">
        {rows.map(row => <div className="workflow-choice" key={row.name}>
          <span className="workflow-choice-text">
            <strong>{row.display_name || row.name}</strong>
            <small>
              {row.library_version ? `v${row.library_version} · ` : ''}
              {t('{count} 个算子', {count: row.operator_count})}
              {row.tags?.length ? ` · ${row.tags.join(' / ')}` : ''}
            </small>
            {row.summary ? <small>{row.summary}</small> : null}
            {row.reason ? <small>{row.reason}</small> : null}
          </span>
          {row.installed
            ? <span className="route-version">{t('已安装')}</span>
            : <button className="subtle-button" disabled={!!busy || row.compatible === false}
              onClick={() => void install(row)}>
              {busy === row.name ? t('正在安装…') : t('安装')}
            </button>}
        </div>)}
        {!rows.length && !loading ? <div className="modal-empty"><Package size={24}/><p>{t('目录中没有匹配的算子库')}</p></div> : null}
      </div>
    </div>
    <p className="operator-install-note">
      {t('目录来自仓库正式发布，安装包在本地校验 SHA-256 后才进入算子库。')}
    </p>
  </section>;
}
