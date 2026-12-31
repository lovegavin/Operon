import {useState} from 'react';
import {api, ApiError} from './api';
import {t} from './i18n';

/**
 * Local sign-in gate. The root exchanges the account password for a
 * short-lived bearer token; the token lives in memory only, so a page refresh
 * either gets it re-injected by the desktop shell or asks for the password
 * again. The desktop shell normally injects a token and this page never shows.
 */
export function LoginPage({onSuccess}: {onSuccess: () => void}) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await api.login(username.trim(), password);
      setPassword('');
      onSuccess();
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) {
        setError(t('用户名或密码不正确。'));
      } else {
        setError((failure as Error).message || t('登录失败，请重试。'));
      }
    } finally {
      setBusy(false);
    }
  }

  const field = {
    padding: '9px 12px', borderRadius: 'var(--radius-md)',
    border: '1px solid var(--border-strong, var(--border))',
    background: 'var(--surface)', color: 'var(--text-primary)', fontSize: 'var(--font-md)',
  } as const;
  return (
    <div className="boot-state" role="status" aria-live="polite">
      <div className="brand-mark" aria-hidden />
      <h1>OperonSI</h1>
      <p>{t('请输入 OperonSI 账户的用户名和密码以连接本地工作台。')}</p>
      <form onSubmit={submit} style={{display: 'grid', gap: '10px', width: 'min(360px, calc(100vw - 48px))'}}>
        <input
          name="username" autoComplete="username" placeholder={t('用户名')} value={username}
          disabled={busy} required autoFocus
          onChange={event => setUsername(event.target.value)} style={field}
        />
        <input
          name="password" type="password" autoComplete="current-password"
          placeholder={t('密码')} value={password} disabled={busy} required
          onChange={event => setPassword(event.target.value)} style={field}
        />
        {error ? <p role="alert" style={{color: 'var(--danger, #c0392b)'}}>{error}</p> : null}
        <button className="primary-button" type="submit" disabled={busy || !username.trim() || !password}>
          {busy ? t('登录中…') : t('登录')}
        </button>
      </form>
    </div>
  );
}
