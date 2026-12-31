import { useEffect, useState } from "react";
import { ApiError, StudioApi, errorMessage } from "./api";
import type { Bootstrap, SessionAccount, StatusInfo } from "./types";
import { Login } from "./Login";
import { StatusPage } from "./StatusPage";
import { CatalogPage } from "./CatalogPage";
import { ReceiptsPage } from "./ReceiptsPage";
import { ConsolePage } from "./ConsolePage";

type Page = "status" | "catalog" | "receipts" | "console";

const PAGES: Array<{ id: Page; label: string }> = [
  { id: "status", label: "状态" },
  { id: "catalog", label: "命令" },
  { id: "receipts", label: "收据" },
  { id: "console", label: "控制台" },
];

function shortId(id: string | undefined): string {
  if (!id) return "—";
  return id.length > 14 ? `${id.slice(0, 12)}…` : id;
}

export function App({ api }: { api: StudioApi }) {
  const [boot, setBoot] = useState<Bootstrap | null>(null);
  const [bootError, setBootError] = useState("");
  const [account, setAccount] = useState<SessionAccount | null>(() => api.getAccount());
  const [page, setPage] = useState<Page>("status");
  const [online, setOnline] = useState(false);

  useEffect(() => {
    api
      .bootstrap()
      .then((value) => {
        setBoot(value);
        setOnline(true);
      })
      .catch((err) => setBootError(errorMessage(err)));

    if (api.getToken()) {
      api
        .status()
        .then((value: StatusInfo) => {
          setOnline(true);
          setBoot((current) => current ?? {
            schema: "bootstrap/1",
            product: value.product,
            root_id: value.root_id,
            mode: value.mode,
            bootstrap_required: false,
          });
        })
        .catch((err) => {
          if (err instanceof ApiError && err.status === 401) {
            api.setToken(null);
            api.setAccount(null);
            setAccount(null);
          }
        });
    }
  }, []);

  const unauthorized = () => {
    api.setToken(null);
    api.setAccount(null);
    setAccount(null);
    setPage("status");
  };

  if (!account) {
    return (
      <Login
        bootstrapRequired={boot?.bootstrap_required ?? false}
        login={async (name, password) => {
          const session = await api.login(name, password);
          const next = { name: session.account.name, role: session.account.role };
          api.setAccount(next);
          setAccount(next);
          setOnline(true);
        }}
      />
    );
  }

  return (
    <div className="v0-shell">
      <header className="v0-topbar">
        <div className="v0-brand">
          <strong>OperonSI</strong>
          <span className="v0-muted">
            {boot ? `${boot.product.version} · build ${boot.product.build}` : "0.0.0"}
          </span>
        </div>
        <div className="v0-topmeta">
          <span title={boot?.root_id ?? ""}>root {shortId(boot?.root_id)}</span>
          <span>{boot?.mode ?? "local"}</span>
          <span className={online ? "v0-ok" : "v0-bad"}>{online ? "已连接" : "离线"}</span>
          <span>
            {account.name} · {account.role}
          </span>
          <button
            className="v0-ghost"
            onClick={async () => {
              await api.logout().catch(() => undefined);
              setAccount(null);
            }}
          >
            登出
          </button>
        </div>
      </header>

      {bootError ? <p className="v0-error v0-top-error">{bootError}</p> : null}

      <div className="v0-body">
        <nav className="v0-nav">
          {PAGES.map((item) => (
            <button
              key={item.id}
              className={`v0-nav-item${page === item.id ? " is-active" : ""}`}
              onClick={() => setPage(item.id)}
            >
              {item.label}
            </button>
          ))}
        </nav>
        <main className="v0-main">
          {page === "status" ? (
            <StatusPage load={() => api.status()} onUnauthorized={unauthorized} />
          ) : null}
          {page === "catalog" ? (
            <CatalogPage
              load={() => api.catalog()}
              execute={(body) => api.execute(body)}
              role={account.role}
              onUnauthorized={unauthorized}
            />
          ) : null}
          {page === "receipts" ? (
            <ReceiptsPage
              load={(params) => api.receipts(params)}
              loadDetail={(id) => api.receipt(id)}
              loadConsole={(id) => api.console(id)}
              onUnauthorized={unauthorized}
            />
          ) : null}
          {page === "console" ? (
            <ConsolePage
              loadConsole={(id) => api.console(id)}
              initialId={null}
              onUnauthorized={unauthorized}
            />
          ) : null}
        </main>
      </div>
    </div>
  );
}

export default App;
