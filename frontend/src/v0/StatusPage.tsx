import { useEffect, useState } from "react";
import { ApiError, errorMessage } from "./api";
import type { StatusInfo } from "./types";

export interface StatusViewProps {
  status: StatusInfo | null;
  loading: boolean;
  error: string;
  onRefresh: () => void;
}

function shortId(id: string): string {
  return id.length > 16 ? `${id.slice(0, 12)}…` : id;
}

export function StatusView({ status, loading, error, onRefresh }: StatusViewProps) {
  return (
    <section className="v0-page">
      <header className="v0-page-head">
        <h2>状态</h2>
        <button className="v0-ghost" onClick={onRefresh} disabled={loading}>
          {loading ? "刷新中…" : "刷新"}
        </button>
      </header>

      {error ? (
        <p className="v0-error" role="alert">
          {error}
        </p>
      ) : null}

      {status ? (
        <>
          <div className="v0-grid">
            <div className="v0-card v0-metric">
              <span className="v0-label">产品</span>
              <strong>
                {status.product.version} · build {status.product.build}
              </strong>
            </div>
            <div className="v0-card v0-metric">
              <span className="v0-label">root_id</span>
              <strong title={status.root_id}>{shortId(status.root_id)}</strong>
            </div>
            <div className="v0-card v0-metric">
              <span className="v0-label">mode</span>
              <strong>{status.mode}</strong>
            </div>
            <div className="v0-card v0-metric">
              <span className="v0-label">宿主</span>
              <strong>{status.host.state}</strong>
              <span className="v0-muted">
                {status.host.pid ? `pid ${status.host.pid}` : "无进程"}
                {status.host.since ? ` · since ${status.host.since}` : ""}
              </span>
            </div>
          </div>

          <div className="v0-card">
            <h3>计数</h3>
            {Object.keys(status.counts).length === 0 ? (
              <p className="v0-muted">没有计数项。</p>
            ) : (
              <table className="v0-table">
                <tbody>
                  {Object.entries(status.counts).map(([key, value]) => (
                    <tr key={key}>
                      <td>{key}</td>
                      <td className="v0-num">{value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          <div className="v0-card">
            <h3>警告</h3>
            {status.warnings.length === 0 ? (
              <p className="v0-muted">没有警告。</p>
            ) : (
              <ul className="v0-warnings">
                {status.warnings.map((warning, index) => (
                  <li key={index}>{warning}</li>
                ))}
              </ul>
            )}
          </div>
        </>
      ) : !loading && !error ? (
        <p className="v0-muted">还没有数据。</p>
      ) : null}
    </section>
  );
}

export interface StatusPageProps {
  load: () => Promise<StatusInfo>;
  onUnauthorized: () => void;
}

export function StatusPage({ load, onUnauthorized }: StatusPageProps) {
  const [status, setStatus] = useState<StatusInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const refresh = () => {
    setLoading(true);
    setError("");
    load()
      .then(setStatus)
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) onUnauthorized();
        else setError(errorMessage(err));
      })
      .finally(() => setLoading(false));
  };

  useEffect(refresh, []);

  return <StatusView status={status} loading={loading} error={error} onRefresh={refresh} />;
}
