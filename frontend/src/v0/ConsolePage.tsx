import { useEffect, useState } from "react";
import { ApiError, errorMessage } from "./api";
import type { ConsoleText } from "./types";

export interface ConsoleViewProps {
  receiptId: string;
  text: ConsoleText | null;
  loading: boolean;
  error: string;
  onId: (id: string) => void;
  onLoad: () => void;
}

export function ConsoleView({ receiptId, text, loading, error, onId, onLoad }: ConsoleViewProps) {
  return (
    <section className="v0-page">
      <header className="v0-page-head">
        <h2>控制台</h2>
      </header>
      <p className="v0-hint">按 receipt id 读取一次执行的 console 输出；参数来自收据页面的链接。</p>
      <div className="v0-row">
        <input
          className="v0-search"
          placeholder="receipt id（如 rcpt_…）"
          value={receiptId}
          onChange={(event) => onId(event.target.value)}
        />
        <button className="v0-ghost" onClick={onLoad} disabled={loading || !receiptId.trim()}>
          {loading ? "加载中…" : "加载"}
        </button>
      </div>

      {error ? (
        <p className="v0-error" role="alert">
          {error}
        </p>
      ) : null}

      {text ? (
        <div className="v0-card">
          <p className="v0-muted">
            {text.bytes ?? "?"} bytes{text.truncated ? " · 已截断" : ""}
          </p>
          <pre className="v0-pre">{text.text || "（空）"}</pre>
        </div>
      ) : (
        <p className="v0-muted">还没有加载内容。</p>
      )}
    </section>
  );
}

export interface ConsolePageProps {
  loadConsole: (id: string) => Promise<ConsoleText>;
  initialId?: string | null;
  onUnauthorized: () => void;
}

export function ConsolePage({ loadConsole, initialId, onUnauthorized }: ConsolePageProps) {
  const [receiptId, setReceiptId] = useState(initialId ?? "");
  const [text, setText] = useState<ConsoleText | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const load = () => {
    const id = receiptId.trim();
    if (!id) return;
    setLoading(true);
    setError("");
    loadConsole(id)
      .then(setText)
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) onUnauthorized();
        else setError(errorMessage(err));
      })
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    if (initialId) load();
  }, [initialId]);

  return (
    <ConsoleView
      receiptId={receiptId}
      text={text}
      loading={loading}
      error={error}
      onId={setReceiptId}
      onLoad={load}
    />
  );
}
