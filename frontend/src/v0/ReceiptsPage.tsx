import { useEffect, useState, type ReactNode } from "react";
import { ApiError, errorMessage } from "./api";
import type { ConsoleText, Receipts, ReceiptSummary } from "./types";

export interface ReceiptsViewProps {
  items: ReceiptSummary[];
  loading: boolean;
  error: string;
  family: string;
  selectedId: string | null;
  onFamily: (family: string) => void;
  onSelect: (id: string) => void;
  onRefresh: () => void;
  children?: ReactNode;
}

function stateBadge(state: string): string {
  if (state === "finished" || state === "ok" || state === "succeeded") return "v0-badge v0-badge-ok";
  if (state === "failed" || state === "error") return "v0-badge v0-badge-bad";
  return "v0-badge";
}

export function ReceiptsView({
  items,
  loading,
  error,
  family,
  selectedId,
  onFamily,
  onSelect,
  onRefresh,
  children,
}: ReceiptsViewProps) {
  return (
    <section className="v0-page">
      <header className="v0-page-head">
        <h2>收据</h2>
        <div className="v0-row">
          <input
            className="v0-search"
            placeholder="按 family 过滤（如 run、slot）"
            value={family}
            onChange={(event) => onFamily(event.target.value)}
          />
          <button className="v0-ghost" onClick={onRefresh} disabled={loading}>
            {loading ? "刷新中…" : "刷新"}
          </button>
        </div>
      </header>

      {error ? (
        <p className="v0-error" role="alert">
          {error}
        </p>
      ) : null}

      <div className="v0-split">
        <div className="v0-list">
          {items.length === 0 ? (
            <p className="v0-muted">还没有收据。执行任意命令后会出现在这里。</p>
          ) : (
            <ul>
              {items.map((item) => (
                <li key={item.receipt_id}>
                  <button
                    className={`v0-list-item${item.receipt_id === selectedId ? " is-active" : ""}`}
                    onClick={() => onSelect(item.receipt_id)}
                  >
                    <span className="v0-item-id">{item.receipt_id}</span>
                    <span className="v0-badges">
                      <span className={stateBadge(item.state)}>{item.state}</span>
                      <span className="v0-badge">{item.command}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="v0-detail">{children}</div>
      </div>
    </section>
  );
}

export interface ReceiptDetailProps {
  id: string;
  detail: unknown;
  consoleText: ConsoleText | null;
  loading: boolean;
  error: string;
}

export function ReceiptDetail({ id, detail, consoleText, loading, error }: ReceiptDetailProps) {
  return (
    <div className="v0-card">
      <h3>
        <code>{id}</code>
      </h3>
      {loading ? <p className="v0-muted">加载中…</p> : null}
      {error ? (
        <p className="v0-error" role="alert">
          {error}
        </p>
      ) : null}
      {consoleText ? (
        <div>
          <h4>console</h4>
          <pre className="v0-pre">{consoleText.text || "（空）"}</pre>
          {consoleText.truncated ? (
            <p className="v0-muted">
              输出被截断（{consoleText.bytes ?? "?"} bytes）。
            </p>
          ) : null}
        </div>
      ) : null}
      {detail ? (
        <div>
          <h4>收据文档</h4>
          <pre className="v0-pre">{JSON.stringify(detail, null, 2)}</pre>
        </div>
      ) : null}
    </div>
  );
}

export interface ReceiptsPageProps {
  load: (params: { family?: string }) => Promise<Receipts>;
  loadDetail: (id: string) => Promise<unknown>;
  loadConsole: (id: string) => Promise<ConsoleText>;
  onUnauthorized: () => void;
}

export function ReceiptsPage({ load, loadDetail, loadConsole, onUnauthorized }: ReceiptsPageProps) {
  const [items, setItems] = useState<ReceiptSummary[]>([]);
  const [family, setFamily] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<unknown>(null);
  const [consoleText, setConsoleText] = useState<ConsoleText | null>(null);
  const [loading, setLoading] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState("");
  const [detailError, setDetailError] = useState("");

  const refresh = () => {
    setLoading(true);
    setError("");
    load({ family: family.trim() || undefined })
      .then((receipts) => setItems(receipts.items ?? []))
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) onUnauthorized();
        else setError(errorMessage(err));
      })
      .finally(() => setLoading(false));
  };

  useEffect(refresh, []);

  const select = (id: string) => {
    setSelectedId(id);
    setDetail(null);
    setConsoleText(null);
    setDetailError("");
    setDetailLoading(true);
    Promise.all([loadDetail(id), loadConsole(id)])
      .then(([receipt, text]) => {
        setDetail(receipt);
        setConsoleText(text);
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) onUnauthorized();
        else setDetailError(errorMessage(err));
      })
      .finally(() => setDetailLoading(false));
  };

  return (
    <ReceiptsView
      items={items}
      loading={loading}
      error={error}
      family={family}
      selectedId={selectedId}
      onFamily={setFamily}
      onSelect={select}
      onRefresh={refresh}
    >
      {selectedId ? (
        <ReceiptDetail
          id={selectedId}
          detail={detail}
          consoleText={consoleText}
          loading={detailLoading}
          error={detailError}
        />
      ) : (
        <p className="v0-muted">从左侧选择一条收据。</p>
      )}
    </ReceiptsView>
  );
}
