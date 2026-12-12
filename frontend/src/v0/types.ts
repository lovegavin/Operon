export interface ProductVersion {
  name?: string;
  version: string;
  build: number;
}

export interface Bootstrap {
  schema: "bootstrap/1";
  product: ProductVersion;
  root_id: string;
  mode: "local" | "external";
  bootstrap_required: boolean;
}

export interface SessionAccount {
  name: string;
  role: string;
}

export interface Session {
  schema: "session/1";
  token: string;
  account: SessionAccount;
  expires_at?: string;
}

export type ArgType = "string" | "integer" | "number" | "boolean" | "enum";

export interface ArgSpec {
  name: string;
  type: ArgType;
  required?: boolean;
  flag?: string | null;
  enum?: string[] | null;
  description?: string;
}

export interface CommandSpec {
  id: string;
  family: string;
  verb: string;
  kind: "builtin" | "module";
  summary: string;
  args: ArgSpec[];
  roles: string[];
  mutates: boolean;
  requires_receipt: boolean;
  ticket: "none" | "elevated";
  to_ui: boolean;
}

export interface Catalog {
  schema: "catalog/1";
  commands: CommandSpec[];
}

export interface HostInfo {
  state: string;
  pid?: number | null;
  since?: string | null;
}

export interface StatusInfo {
  schema: "status/1";
  product: ProductVersion;
  root_id: string;
  mode: "local" | "external";
  host: HostInfo;
  counts: Record<string, number>;
  warnings: string[];
}

export interface ExecuteResult {
  schema: "execute/1";
  ok: boolean;
  exit_code: number;
  receipt_id?: string | null;
  result?: unknown;
  console?: { stdout?: string; stderr?: string };
}

export interface ReceiptSummary {
  receipt_id: string;
  command: string;
  state: string;
  started_at?: string | null;
  finished_at?: string | null;
  seq?: number | null;
  plan_id?: string | null;
}

export interface Receipts {
  schema: "receipts/1";
  items: ReceiptSummary[];
}

export interface ConsoleText {
  schema: "console/1";
  text: string;
  truncated?: boolean;
  bytes?: number;
}

export interface ApiErrorBody {
  schema: "error/1";
  error: { code: string; message?: string };
}
