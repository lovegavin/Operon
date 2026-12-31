import {useEffect, useState} from 'react';
import {ArrowsClockwise, CheckCircle, CloudArrowDown, WarningCircle} from '@phosphor-icons/react';
import {updates, type UpdateReceipt} from './updateClient';
import {t} from './i18n';

type Phase = '' | 'check' | 'download' | 'apply';

const LABELS: Record<string, string> = {
  idle: '尚未检查更新。',
  up_to_date: '已是最新版本。',
  update_available: '发现新版本。',
  ready: '更新已下载，可以安装。',
  disabled: '更新检查已关闭（OPERONSI_UPDATES=off）。',
  offline: '无法连接 GitHub。',
  no_release: '仓库还没有发布版本。',
  unsupported_platform: '该版本没有当前平台的安装包。',
};

function label(state: string) {
  return LABELS[state] || state;
}

/**
 * Update section: shows the installed version, checks GitHub, downloads and
 * applies the setup. Every click ends in a visible sentence (success or the
 * server's verbatim error), never a silent button.
 */
export function UpdatesSection() {
  const [receipt, setReceipt] = useState<UpdateReceipt | null>(null);
  const [phase, setPhase] = useState<Phase>('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  async function refresh() {
    try {
      setReceipt(await updates.state());
    } catch (failure) {
      setError((failure as Error).message || t('读取更新状态未完成。'));
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  async function run(kind: Phase, work: () => Promise<UpdateReceipt>, pending: string) {
    setPhase(kind);
    setError('');
    setNotice(pending);
    try {
      const next = await work();
      setReceipt(next);
      const message = next.message || t('已完成。');
      if (next.state === 'up_to_date' || next.state === 'update_available'
        || next.state === 'ready' || next.state === 'enabled') {
        setNotice(message);
        setError('');
      } else if (next.state === 'idle' || next.state === 'applied' || next.state === 'disabled') {
        setNotice(message);
      } else {
        setError(message);
      }
    } catch (failure) {
      setError((failure as Error).message || t('操作未完成，请重试。'));
    } finally {
      setPhase('');
    }
  }

  const state = receipt?.state || '';
  const installed = receipt?.installed_version || '';
  const available = receipt?.current_version || '';
  return <div className="updates-section">
    <p className="operator-install-note">
      {t('当前版本')} · <strong>{installed ? `v${installed}` : t('未知')}</strong>
      {receipt?.platform ? ` · ${receipt.platform}/${receipt.arch || ''}` : ''}
    </p>
    <p className="updates-state">
      {state === 'update_available' || state === 'ready'
        ? <WarningCircle size={16}/>
        : <CheckCircle size={16}/>}
      <span>{installed ? label(state) : t('正在读取当前版本…')}</span>
      {available && state !== 'up_to_date' ? <strong>{`v${available}`}</strong> : null}
    </p>
    <div className="updates-actions">
      <button className="subtle-button" disabled={!!phase}
        onClick={() => void run('check', () => updates.check('stable', true), t('正在检查 GitHub 上的最新版本…'))}>
        <ArrowsClockwise size={16}/>{phase === 'check' ? t('正在检查…') : t('检查更新')}
      </button>
      <button className="subtle-button" disabled={!!phase || state !== 'update_available'}
        onClick={() => void run('download', () => updates.download(), t('正在下载更新包…'))}>
        <CloudArrowDown size={16}/>{phase === 'download' ? t('正在下载…') : t('下载更新')}
      </button>
      <button className="primary-button" disabled={!!phase || state !== 'ready'}
        onClick={() => void run('apply', () => updates.apply(), t('正在启动安装程序…'))}>
        <CheckCircle size={16}/>{phase === 'apply' ? t('正在安装…') : t('安装并重启')}
      </button>
    </div>
    {notice ? <p className="operator-install-note" role="status">{notice}</p> : null}
    {error ? <p className="operator-install-error" role="alert">{error}</p> : null}
    <p className="operator-install-note">
      {t('更新只从 github.com/lovegavin/OperonSI 的正式发布下载，并校验 SHA-256 后再安装；安装器会保留当前工作区。')}
    </p>
  </div>;
}
