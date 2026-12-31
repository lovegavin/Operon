import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  ApiError,
  StudioApi,
  buildExecuteRequest,
  errorMessage,
  type StorageLike,
} from "./api";
import { LoginView } from "./Login";
import { StatusView } from "./StatusPage";
import {
  CatalogView,
  CommandForm,
  buildArgs,
  initialValues,
  validateForm,
} from "./CatalogPage";
import { ReceiptsView, ReceiptDetail } from "./ReceiptsPage";
import { ConsoleView } from "./ConsolePage";
import App from "./App";
import type {
  CommandSpec,
  ConsoleText,
  ReceiptSummary,
  StatusInfo,
} from "./types";

class MemoryStorage implements StorageLike {
  private readonly map = new Map<string, string>();
  getItem(key: string): string | null {
    return this.map.has(key) ? (this.map.get(key) as string) : null;
  }
  setItem(key: string, value: string): void {
    this.map.set(key, value);
  }
  removeItem(key: string): void {
    this.map.delete(key);
  }
}

type Handler = (url: string, init?: RequestInit) => Response;

function apiWith(handler: Handler) {
  const storage = new MemoryStorage();
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    return handler(url, init);
  }) as typeof fetch;
  return { api: new StudioApi({ fetchImpl, storage }), calls, storage };
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const slotCommand: CommandSpec = {
  id: "slot.install",
  family: "slot",
  verb: "install",
  kind: "builtin",
  summary: "安装一个槽版本",
  args: [
    { name: "name", type: "string", required: true },
    { name: "version", type: "string", required: true, enum: ["1.0.0", "2.0.0"] },
    { name: "force", type: "boolean" },
  ],
  roles: ["owner", "admin", "agent"],
  mutates: true,
  requires_receipt: true,
  ticket: "elevated",
  to_ui: true,
};

const readCommand: CommandSpec = {
  id: "status.read",
  family: "status",
  verb: "read",
  kind: "builtin",
  summary: "读取状态",
  args: [],
  roles: ["owner", "admin", "agent"],
  mutates: false,
  requires_receipt: false,
  ticket: "none",
  to_ui: true,
};

const status: StatusInfo = {
  schema: "status/1",
  product: { version: "0.0.0", build: 7 },
  root_id: "root_0123456789abcdef",
  mode: "local",
  host: { state: "running", pid: 42, since: "2026-12-12T10:00:00Z" },
  counts: { accounts: 2, slots: 1 },
  warnings: ["slot 2.0.0 未安装"],
};

describe("api", () => {
  it("logs in, keeps the token and the account, never the password", async () => {
    const { api, calls, storage } = apiWith((url) => {
      expect(url).toBe("/api/auth/login");
      return json({
        schema: "session/1",
        token: "tok_1",
        account: { name: "gavin", role: "owner" },
        expires_at: "2026-12-19T10:00:00Z",
      });
    });
    const session = await api.login("gavin", "secret");
    expect(session.token).toBe("tok_1");
    expect(api.getToken()).toBe("tok_1");
    expect(api.getAccount()).toEqual({ name: "gavin", role: "owner" });
    expect(JSON.stringify(storage.getItem("operonsi-v0-account"))).not.toContain("secret");
    const body = JSON.parse(String(calls[0]?.init?.body));
    expect(body).toEqual({ account: "gavin", password: "secret" });
  });

  it("turns an error envelope into a typed ApiError", async () => {
    const { api } = apiWith(() =>
      json({ schema: "error/1", error: { code: "permission_denied", message: "nope" } }, 403),
    );
    await expect(api.status()).rejects.toMatchObject({
      code: "permission_denied",
      status: 403,
    });
  });

  it("builds receipt query strings", async () => {
    const { api, calls } = apiWith(() =>
      json({ schema: "receipts/1", items: [] }),
    );
    api.setToken("tok_1");
    await api.receipts({ limit: 5, family: "run" });
    expect(calls[0]?.url).toBe("/api/receipts?limit=5&family=run");
    expect((calls[0]?.init?.headers as Record<string, string>).Authorization).toBe(
      "Bearer tok_1",
    );
  });

  it("omits an empty ticket from the execute request", () => {
    expect(buildExecuteRequest("status.read", {}, "  ")).toEqual({
      command: "status.read",
      args: {},
    });
    expect(buildExecuteRequest("slot.install", { name: "s" }, " t1 ")).toEqual({
      command: "slot.install",
      args: { name: "s" },
      ticket: "t1",
    });
  });

  it("maps friendly messages for common codes", () => {
    expect(errorMessage(new ApiError("invalid_credentials", "bad", 401))).toContain(
      "账号或密码",
    );
    expect(errorMessage(new ApiError("account_locked", "locked", 423))).toContain("锁定");
    expect(errorMessage(new ApiError("weird_code", "boom", 500))).toContain("weird_code");
  });
});

describe("login view", () => {
  it("shows the bootstrap hint and masks the password", () => {
    const html = renderToStaticMarkup(
      <LoginView bootstrapRequired busy={false} error="" onSubmit={() => undefined} />,
    );
    expect(html).toContain("还没有管理员账号");
    expect(html).toContain("operonsi account bootstrap-token");
    expect(html).toContain('type="password"');
    expect(html).not.toContain("sessionStorage");
  });

  it("shows login errors", () => {
    const html = renderToStaticMarkup(
      <LoginView
        bootstrapRequired={false}
        busy={false}
        error="账号或密码不正确。"
        onSubmit={() => undefined}
      />,
    );
    expect(html).toContain("账号或密码不正确");
  });

  it("renders the login form before any token exists", () => {
    const storage = new MemoryStorage();
    const api = new StudioApi({ storage, fetchImpl: (() => new Response("")) as unknown as typeof fetch });
    const html = renderToStaticMarkup(<App api={api} />);
    expect(html).toContain("登录");
    expect(html).toContain('type="password"');
  });
});

describe("status view", () => {
  it("renders version, build, host and warnings", () => {
    const html = renderToStaticMarkup(
      <StatusView status={status} loading={false} error="" onRefresh={() => undefined} />,
    );
    expect(html).toContain("0.0.0");
    expect(html).toContain("build");
    expect(html).toContain("root_0123456");
    expect(html).toContain("running");
    expect(html).toContain("slot 2.0.0 未安装");
    expect(html).toContain("accounts");
  });

  it("shows the error instead of data", () => {
    const html = renderToStaticMarkup(
      <StatusView status={null} loading={false} error="失败" onRefresh={() => undefined} />,
    );
    expect(html).toContain("失败");
  });
});

describe("command catalog", () => {
  it("lists commands by family with role and ticket badges", () => {
    const html = renderToStaticMarkup(
      <CatalogView
        commands={[slotCommand, readCommand]}
        query=""
        selectedId={null}
        role="owner"
        onQuery={() => undefined}
        onSelect={() => undefined}
      />,
    );
    expect(html).toContain("slot.install");
    expect(html).toContain("status.read");
    expect(html).toContain("ticket");
    expect(html).toContain("builtin");
  });

  it("filters by search text", () => {
    const html = renderToStaticMarkup(
      <CatalogView
        commands={[slotCommand, readCommand]}
        query="status"
        selectedId={null}
        role="owner"
        onQuery={() => undefined}
        onSelect={() => undefined}
      />,
    );
    expect(html).toContain("status.read");
    expect(html).not.toContain("slot.install");
  });

  it("converts form values by declared argument type", () => {
    const values = initialValues(slotCommand);
    values.name = " python ";
    values.version = "2.0.0";
    values.force = true;
    expect(buildArgs(slotCommand, values)).toEqual({
      name: "python",
      version: "2.0.0",
      force: true,
    });
  });

  it("requires mandatory arguments and a ticket", () => {
    const errors = validateForm(slotCommand, initialValues(slotCommand), "");
    expect(errors).toEqual([
      "缺少必填参数 name",
      "缺少必填参数 version",
      "该命令需要一次性 ticket（由 operonsi elevated issue 签发）",
    ]);
  });

  it("blocks mutating commands for the agent role", () => {
    const html = renderToStaticMarkup(
      <CommandForm
        spec={slotCommand}
        role="agent"
        busy={false}
        result={null}
        error=""
        onSubmit={() => undefined}
      />,
    );
    expect(html).toContain("agent 角色只有只读权限");
    expect(html).toContain("disabled");
    expect(html).toContain("一次性 ticket");
  });

  it("renders an execute result with receipt and console", () => {
    const html = renderToStaticMarkup(
      <CommandForm
        spec={readCommand}
        role="owner"
        busy={false}
        result={{
          schema: "execute/1",
          ok: true,
          exit_code: 0,
          receipt_id: "rcpt_1",
          result: { ok: true },
          console: { stdout: "hello", stderr: "" },
        }}
        error=""
        onSubmit={() => undefined}
      />,
    );
    expect(html).toContain("rcpt_1");
    expect(html).toContain("hello");
  });
});

describe("receipts and console", () => {
  const item: ReceiptSummary = {
    receipt_id: "rcpt_1",
    command: "run.run",
    state: "finished",
    started_at: "2026-12-12T10:00:00Z",
    finished_at: "2026-12-12T10:00:02Z",
  };

  it("shows an empty state before anything ran", () => {
    const html = renderToStaticMarkup(
      <ReceiptsView
        items={[]}
        loading={false}
        error=""
        family=""
        selectedId={null}
        onFamily={() => undefined}
        onSelect={() => undefined}
        onRefresh={() => undefined}
      />,
    );
    expect(html).toContain("还没有收据");
  });

  it("lists receipts with state badges", () => {
    const html = renderToStaticMarkup(
      <ReceiptsView
        items={[item]}
        loading={false}
        error=""
        family=""
        selectedId="rcpt_1"
        onFamily={() => undefined}
        onSelect={() => undefined}
        onRefresh={() => undefined}
      >
        <ReceiptDetail id="rcpt_1" detail={{ schema: "receipt/1" }} consoleText={null} loading={false} error="" />
      </ReceiptsView>,
    );
    expect(html).toContain("rcpt_1");
    expect(html).toContain("finished");
    expect(html).toContain("receipt/1");
  });

  it("renders console text with truncation notice", () => {
    const text: ConsoleText = {
      schema: "console/1",
      text: "line one",
      truncated: true,
      bytes: 2048,
    };
    const html = renderToStaticMarkup(
      <ConsoleView
        receiptId="rcpt_1"
        text={text}
        loading={false}
        error=""
        onId={() => undefined}
        onLoad={() => undefined}
      />,
    );
    expect(html).toContain("line one");
    expect(html).toContain("已截断");
  });
});
