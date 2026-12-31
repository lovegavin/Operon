import type {
  Bootstrap,
  Catalog,
  ConsoleText,
  ExecuteResult,
  Receipts,
  Session,
  SessionAccount,
  StatusInfo,
} from "./types";

const TOKEN_KEY = "operonsi-v0-token";
const ACCOUNT_KEY = "operonsi-v0-account";

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

export class ApiError extends Error {
  readonly code: string;
  readonly status: number;

  constructor(code: string, message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
  }
}

function defaultStorage(): StorageLike | null {
  try {
    if (typeof window !== "undefined" && window.sessionStorage) {
      return window.sessionStorage;
    }
  } catch {
    // Session storage may be unavailable (private mode, file://).
  }
  return null;
}

export interface ApiOptions {
  baseUrl?: string;
  fetchImpl?: typeof fetch;
  storage?: StorageLike | null;
}

export interface ExecuteRequest {
  command: string;
  args: Record<string, unknown>;
  ticket?: string;
}

export function buildExecuteRequest(
  command: string,
  args: Record<string, unknown> = {},
  ticket?: string,
): ExecuteRequest {
  const body: ExecuteRequest = { command, args };
  const trimmed = (ticket ?? "").trim();
  if (trimmed) body.ticket = trimmed;
  return body;
}

export class StudioApi {
  private readonly base: string;
  private readonly fetchImpl: typeof fetch;
  private readonly storage: StorageLike | null;
  private token: string | null;

  constructor(options: ApiOptions = {}) {
    this.base = options.baseUrl ?? "";
    this.fetchImpl = options.fetchImpl ?? ((input, init) => fetch(input, init));
    this.storage = options.storage === undefined ? defaultStorage() : options.storage;
    this.token = this.storage?.getItem(TOKEN_KEY) ?? null;
  }

  getToken(): string | null {
    return this.token;
  }

  setToken(token: string | null): void {
    this.token = token;
    if (!this.storage) return;
    if (token) this.storage.setItem(TOKEN_KEY, token);
    else this.storage.removeItem(TOKEN_KEY);
  }

  getAccount(): SessionAccount | null {
    const raw = this.storage?.getItem(ACCOUNT_KEY);
    if (!raw) return null;
    try {
      const parsed = JSON.parse(raw) as Partial<SessionAccount>;
      if (typeof parsed.name === "string" && typeof parsed.role === "string") {
        return { name: parsed.name, role: parsed.role };
      }
    } catch {
      // Ignore malformed local state; the next login rewrites it.
    }
    return null;
  }

  setAccount(account: SessionAccount | null): void {
    if (!this.storage) return;
    if (account) this.storage.setItem(ACCOUNT_KEY, JSON.stringify(account));
    else this.storage.removeItem(ACCOUNT_KEY);
  }

  async bootstrap(): Promise<Bootstrap> {
    return this.request<Bootstrap>("GET", "/api/bootstrap", undefined, false);
  }

  async login(account: string, password: string): Promise<Session> {
    const session = await this.request<Session>("POST", "/api/auth/login", { account, password }, false);
    this.setToken(session.token);
    this.setAccount(session.account);
    return session;
  }

  async logout(): Promise<void> {
    try {
      await this.request<unknown>("POST", "/api/auth/logout", undefined, true);
    } finally {
      this.setToken(null);
      this.setAccount(null);
    }
  }

  async catalog(): Promise<Catalog> {
    return this.request<Catalog>("GET", "/api/catalog", undefined, true);
  }

  async status(): Promise<StatusInfo> {
    return this.request<StatusInfo>("GET", "/api/status", undefined, true);
  }

  async execute(body: ExecuteRequest): Promise<ExecuteResult> {
    return this.request<ExecuteResult>("POST", "/api/execute", body, true);
  }

  async receipts(params: { limit?: number; family?: string } = {}): Promise<Receipts> {
    const query = new URLSearchParams();
    if (params.limit) query.set("limit", String(params.limit));
    if (params.family) query.set("family", params.family);
    const suffix = query.toString();
    return this.request<Receipts>("GET", `/api/receipts${suffix ? `?${suffix}` : ""}`, undefined, true);
  }

  async receipt(id: string): Promise<unknown> {
    return this.request<unknown>("GET", `/api/receipts/${encodeURIComponent(id)}`, undefined, true);
  }

  async console(id: string): Promise<ConsoleText> {
    return this.request<ConsoleText>(
      "GET",
      `/api/receipts/${encodeURIComponent(id)}/console`,
      undefined,
      true,
    );
  }

  private async request<T>(
    method: "GET" | "POST",
    path: string,
    body?: unknown,
    auth = true,
  ): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (auth && this.token) headers.Authorization = `Bearer ${this.token}`;

    let response: Response;
    try {
      response = await this.fetchImpl(`${this.base}${path}`, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch (err) {
      throw new ApiError("network_error", err instanceof Error ? err.message : "网络请求失败", 0);
    }

    const text = await response.text();
    let payload: unknown = null;
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        payload = text;
      }
    }

    if (!response.ok) {
      const error = (payload as { error?: { code?: string; message?: string } } | null)?.error;
      const code = error?.code ?? `http_${response.status}`;
      const message = error?.message ?? response.statusText ?? "请求失败";
      throw new ApiError(code, message, response.status);
    }
    return payload as T;
  }
}

const MESSAGES: Record<string, string> = {
  invalid_credentials: "账号或密码不正确。",
  account_locked: "账号因连续失败被锁定，请稍后再试或由管理员解锁。",
  account_disabled: "账号已禁用。",
  permission_denied: "当前账号没有执行该命令的权限。",
  ticket_required: "该命令需要一次性 ticket。",
  ticket_invalid: "ticket 无效、已过期或已被使用。",
  bootstrap_required: "还没有管理员账号，请先完成引导。",
  mcp_token_invalid: "MCP token 无效。",
  network_error: "无法连接本地 OperonSI 根，请确认服务已启动。",
};

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return MESSAGES[error.code] ?? `${error.code}：${error.message}`;
  }
  if (error instanceof Error) return error.message;
  return String(error);
}
