import { useState } from "react";
import { errorMessage } from "./api";

export interface LoginViewProps {
  bootstrapRequired: boolean;
  busy: boolean;
  error: string;
  onSubmit: (account: string, password: string) => void;
}

export function LoginView({ bootstrapRequired, busy, error, onSubmit }: LoginViewProps) {
  const [account, setAccount] = useState("");
  const [password, setPassword] = useState("");

  return (
    <main className="v0-login">
      <form
        className="v0-card v0-login-card"
        onSubmit={(event) => {
          event.preventDefault();
          if (busy) return;
          onSubmit(account.trim(), password);
        }}
      >
        <h1>OperonSI</h1>
        <p className="v0-muted">0.0.0 · 本地产品壳</p>

        {bootstrapRequired ? (
          <div className="v0-notice" role="status">
            <strong>还没有管理员账号。</strong>
            <p>
              先在终端运行 `operonsi account bootstrap-token` 生成一次性引导 token，再运行
              `operonsi account bootstrap` 创建第一个管理员账号，然后回到此处登录。
            </p>
          </div>
        ) : null}

        <label className="v0-field">
          <span>账号</span>
          <input
            name="account"
            autoComplete="username"
            value={account}
            onChange={(event) => setAccount(event.target.value)}
            required
          />
        </label>

        <label className="v0-field">
          <span>密码</span>
          <input
            name="password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
        </label>

        {error ? (
          <p className="v0-error" role="alert">
            {error}
          </p>
        ) : null}

        <button className="v0-primary" type="submit" disabled={busy}>
          {busy ? "登录中…" : "登录"}
        </button>
        <p className="v0-hint">密码只用于这一次登录，不会保存在浏览器里。</p>
      </form>
    </main>
  );
}

export interface LoginProps {
  bootstrapRequired: boolean;
  login: (account: string, password: string) => Promise<void>;
}

export function Login({ bootstrapRequired, login }: LoginProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  return (
    <LoginView
      bootstrapRequired={bootstrapRequired}
      busy={busy}
      error={error}
      onSubmit={async (account, password) => {
        setBusy(true);
        setError("");
        try {
          await login(account, password);
        } catch (err) {
          setError(errorMessage(err));
        } finally {
          setBusy(false);
        }
      }}
    />
  );
}
