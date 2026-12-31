import { useEffect, useMemo, useState, type ReactElement, type ReactNode } from "react";
import { ApiError, buildExecuteRequest, errorMessage } from "./api";
import type { ArgSpec, Catalog, CommandSpec, ExecuteResult } from "./types";

export type FormValue = string | boolean;

export function initialValues(spec: CommandSpec): Record<string, FormValue> {
  const values: Record<string, FormValue> = {};
  for (const arg of spec.args) {
    values[arg.name] = arg.type === "boolean" ? false : "";
  }
  return values;
}

export function buildArgs(
  spec: CommandSpec,
  values: Record<string, FormValue>,
): Record<string, unknown> {
  const args: Record<string, unknown> = {};
  for (const arg of spec.args) {
    const raw = values[arg.name];
    if (arg.type === "boolean") {
      if (raw === true) args[arg.name] = true;
      continue;
    }
    const text = typeof raw === "string" ? raw.trim() : "";
    if (!text) continue;
    if (arg.type === "integer") {
      const parsed = Number.parseInt(text, 10);
      if (!Number.isNaN(parsed)) args[arg.name] = parsed;
      continue;
    }
    if (arg.type === "number") {
      const parsed = Number.parseFloat(text);
      if (!Number.isNaN(parsed)) args[arg.name] = parsed;
      continue;
    }
    args[arg.name] = text;
  }
  return args;
}

export function validateForm(
  spec: CommandSpec,
  values: Record<string, FormValue>,
  ticket: string,
): string[] {
  const errors: string[] = [];
  for (const arg of spec.args) {
    if (!arg.required) continue;
    const raw = values[arg.name];
    if (arg.type === "boolean") continue;
    if (typeof raw !== "string" || raw.trim() === "") {
      errors.push(`缺少必填参数 ${arg.name}`);
    }
  }
  if (spec.ticket !== "none" && ticket.trim() === "") {
    errors.push("该命令需要一次性 ticket（由 operonsi elevated issue 签发）");
  }
  return errors;
}

function fieldFor(
  arg: ArgSpec,
  value: FormValue,
  onChange: (next: FormValue) => void,
): ReactElement {
  if (arg.type === "boolean") {
    return (
      <label className="v0-check">
        <input
          type="checkbox"
          checked={value === true}
          onChange={(event) => onChange(event.target.checked)}
        />
        <span>{arg.name}</span>
      </label>
    );
  }
  if (arg.type === "enum") {
    return (
      <select value={String(value)} onChange={(event) => onChange(event.target.value)}>
        <option value="">（未选择）</option>
        {(arg.enum ?? []).map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    );
  }
  return (
    <input
      type={arg.type === "integer" || arg.type === "number" ? "number" : "text"}
      value={String(value)}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

export interface CommandFormProps {
  spec: CommandSpec;
  role: string;
  busy: boolean;
  result: ExecuteResult | null;
  error: string;
  onSubmit: (args: Record<string, unknown>, ticket: string) => void;
}

export function CommandForm({ spec, role, busy, result, error, onSubmit }: CommandFormProps) {
  const [values, setValues] = useState<Record<string, FormValue>>(() => initialValues(spec));
  const [ticket, setTicket] = useState("");
  const [formErrors, setFormErrors] = useState<string[]>([]);

  useEffect(() => {
    setValues(initialValues(spec));
    setTicket("");
    setFormErrors([]);
  }, [spec.id]);

  const blockedForAgent = role === "agent" && spec.mutates;

  return (
    <form
      className="v0-card v0-form"
      onSubmit={(event) => {
        event.preventDefault();
        const errors = validateForm(spec, values, ticket);
        setFormErrors(errors);
        if (errors.length > 0 || busy || blockedForAgent) return;
        onSubmit(buildArgs(spec, values), ticket.trim());
      }}
    >
      <h3>
        <code>{spec.id}</code>
      </h3>
      <p className="v0-muted">{spec.summary}</p>

      {spec.args.length === 0 ? (
        <p className="v0-muted">该命令没有参数。</p>
      ) : (
        spec.args.map((arg) => (
          <label className="v0-field" key={arg.name}>
            <span>
              {arg.name}
              {arg.required ? <em className="v0-required"> *</em> : null}
              <small className="v0-muted"> {arg.type}</small>
            </span>
            {fieldFor(arg, values[arg.name] ?? "", (next) =>
              setValues((prev) => ({ ...prev, [arg.name]: next })),
            )}
          </label>
        ))
      )}

      {spec.ticket !== "none" ? (
        <label className="v0-field">
          <span>一次性 ticket</span>
          <input
            name="ticket"
            value={ticket}
            onChange={(event) => setTicket(event.target.value)}
            placeholder="由 operonsi elevated issue 签发"
          />
        </label>
      ) : null}

      {formErrors.length > 0 ? (
        <ul className="v0-error">
          {formErrors.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      ) : null}
      {error ? (
        <p className="v0-error" role="alert">
          {error}
        </p>
      ) : null}
      {blockedForAgent ? (
        <p className="v0-notice">agent 角色只有只读权限，不能执行会改变状态的命令。</p>
      ) : null}

      <button className="v0-primary" type="submit" disabled={busy || blockedForAgent}>
        {busy ? "执行中…" : "执行"}
      </button>

      {result ? (
        <div className="v0-result">
          <p>
            <span className={result.ok ? "v0-ok" : "v0-bad"}>
              {result.ok ? "成功" : "失败"}
            </span>
            {" · exit_code "}
            {result.exit_code}
            {result.receipt_id ? ` · receipt ${result.receipt_id}` : ""}
          </p>
          {result.result !== undefined ? (
            <pre className="v0-pre">{JSON.stringify(result.result, null, 2)}</pre>
          ) : null}
          {result.console?.stdout ? (
            <pre className="v0-pre">{result.console.stdout}</pre>
          ) : null}
          {result.console?.stderr ? (
            <pre className="v0-pre v0-pre-error">{result.console.stderr}</pre>
          ) : null}
        </div>
      ) : null}
    </form>
  );
}

export interface CatalogViewProps {
  commands: CommandSpec[];
  query: string;
  selectedId: string | null;
  role: string;
  onQuery: (query: string) => void;
  onSelect: (id: string) => void;
  children?: ReactNode;
}

export function CatalogView({
  commands,
  query,
  selectedId,
  role,
  onQuery,
  onSelect,
  children,
}: CatalogViewProps) {
  const groups = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const filtered = needle
      ? commands.filter(
          (command) =>
            command.id.toLowerCase().includes(needle) ||
            command.summary.toLowerCase().includes(needle),
        )
      : commands;
    const byFamily = new Map<string, CommandSpec[]>();
    for (const command of filtered) {
      const list = byFamily.get(command.family) ?? [];
      list.push(command);
      byFamily.set(command.family, list);
    }
    return [...byFamily.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [commands, query]);

  return (
    <section className="v0-page">
      <header className="v0-page-head">
        <h2>命令</h2>
        <input
          className="v0-search"
          placeholder="搜索命令 id 或说明"
          value={query}
          onChange={(event) => onQuery(event.target.value)}
        />
      </header>
      <p className="v0-hint">所有按钮都由命令目录生成，界面不内置业务逻辑。</p>

      <div className="v0-split">
        <div className="v0-list">
          {groups.length === 0 ? (
            <p className="v0-muted">没有匹配的命令。</p>
          ) : (
            groups.map(([family, items]) => (
              <div key={family} className="v0-group">
                <h3 className="v0-group-title">{family}</h3>
                <ul>
                  {items
                    .filter((command) => command.to_ui !== false)
                    .map((command) => (
                      <li key={command.id}>
                        <button
                          className={`v0-list-item${command.id === selectedId ? " is-active" : ""}`}
                          onClick={() => onSelect(command.id)}
                        >
                          <span className="v0-item-id">{command.id}</span>
                          <span className="v0-badges">
                            {command.kind === "builtin" ? (
                              <span className="v0-badge">builtin</span>
                            ) : (
                              <span className="v0-badge v0-badge-module">module</span>
                            )}
                            {command.ticket !== "none" ? (
                              <span className="v0-badge v0-badge-ticket">ticket</span>
                            ) : null}
                            {command.roles.map((item) => (
                              <span className="v0-badge" key={item}>
                                {item}
                              </span>
                            ))}
                          </span>
                        </button>
                      </li>
                    ))}
                </ul>
              </div>
            ))
          )}
        </div>
        <div className="v0-detail">{children}</div>
      </div>
    </section>
  );
}

export interface CatalogPageProps {
  load: () => Promise<Catalog>;
  execute: (body: ReturnType<typeof buildExecuteRequest>) => Promise<ExecuteResult>;
  role: string;
  onUnauthorized: () => void;
}

export function CatalogPage({ load, execute, role, onUnauthorized }: CatalogPageProps) {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<ExecuteResult | null>(null);

  useEffect(() => {
    load()
      .then(setCatalog)
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) onUnauthorized();
        else setError(errorMessage(err));
      });
  }, []);

  const selected = catalog?.commands.find((command) => command.id === selectedId) ?? null;

  return (
    <CatalogView
      commands={catalog?.commands ?? []}
      query={query}
      selectedId={selectedId}
      role={role}
      onQuery={setQuery}
      onSelect={(id) => {
        setSelectedId(id);
        setResult(null);
        setError("");
      }}
    >
      {selected ? (
        <CommandForm
          key={selected.id}
          spec={selected}
          role={role}
          busy={busy}
          result={result}
          error={error}
          onSubmit={async (args, ticket) => {
            setBusy(true);
            setError("");
            setResult(null);
            try {
              setResult(await execute(buildExecuteRequest(selected.id, args, ticket)));
            } catch (err) {
              if (err instanceof ApiError && err.status === 401) onUnauthorized();
              else setError(errorMessage(err));
            } finally {
              setBusy(false);
            }
          }}
        />
      ) : (
        <p className="v0-muted">从左侧选择一个命令。</p>
      )}
    </CatalogView>
  );
}
