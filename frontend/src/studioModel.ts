/** Shared Studio UI shapes. Backend routes live in `src/web/studio_api.py`. */

export type ResourceUrl = {url: string; sha256?: string; size?: number; unpack?: boolean};
export type ResourceSource = {kind?: 'local' | 'scp' | 'http' | 'https' | string; type?: string; path: string; url?: string;
  mode?: 'link' | 'hardlink' | 'copy' | string; sha256?: string; size?: number; [key: string]: unknown};

export type PlanEntry = {
  id: string;
  version: string;
  kind: 'interpreter' | 'dependency-set' | 'resource' | string;
  platform: 'win-x64' | 'linux-x64' | 'darwin-arm64' | 'any' | string;
  unpack: 'zip' | 'tar.gz' | 'none' | string;
  sha256?: string;
  size?: number;
  urls?: ResourceUrl[];
  sources?: ResourceSource[];
  requires?: string[];
};

export type PlanDocument = {
  schema?: string;
  plan_id: string;
  source?: {type?: string; [key: string]: unknown};
  platform?: string;
  entries: PlanEntry[];
  bytes_total?: number;
  created_at?: string;
};

export type PlanDraftSummary = {
  draft_id: string;
  title: string;
  plan_id?: string;
  kind?: string;
  source?: string;
  entries: number;
  bytes_total?: number;
  status: string;
  updated_at?: string;
  published?: PublishedRecord | null;
  name?: string;
};

export type PublishedRecord = {path: string; plan_id: string; published_at: string; publisher: string};
export type PublishedPlanSummary = {
  plan_id: string; path: string; title?: string; kind?: string; source?: string;
  entries: number; operators?: number; bytes_total?: number; created_at?: string;
  origin?: Record<string, unknown> | null;
};

export type ReadinessEntry = {id: string; state: string; reason?: string; path?: string};
export type Readiness = {
  status: 'ready' | 'missing' | 'stale' | 'mismatch' | 'transport_unavailable' | 'plan_unavailable' | string;
  entries?: ReadinessEntry[];
  needs_assets?: string[];
  hint?: string;
  store?: string;
  message?: string;
  source?: string;
};

export type PlanCapabilities = {write: boolean; actor?: string | null};
export type PlanDetail = {
  draft: {
    draft_id: string; title: string; plan: PlanDocument;
    created_at?: string; updated_at?: string; updated_by?: string;
    published?: PublishedRecord | null;
  };
  plan: PlanDocument;
  summary: PlanDraftSummary;
  readiness: Readiness;
  capabilities: PlanCapabilities;
};

export type StudioObject = {
  kind: string; id: string; label: string; version?: string; state?: string;
  source?: string; owner?: string; updated_at?: string; detail?: string;
};

export type CapsuleSummary = {
  capsule_id: string; plan_sha256?: string; trust?: string; created_at?: string;
  created_by?: string; slot_abi?: string; status?: string; has_results?: boolean;
  results?: number; steps?: number; size_bytes?: number; path?: string;
};

export type CapsuleBinding = {
  step_id?: string; node_id?: string; library?: string; library_version?: string;
  operator?: string; title?: string;
};

export type CapsuleDetail = {
  capsule_id: string; plan_sha256?: string; verified?: boolean; ok?: boolean;
  error?: {code?: string; message?: string} | null;
  identity?: Record<string, unknown>; manifest?: Record<string, unknown> | null;
  status?: string; acceptance?: {decision?: string; accepted_by?: string; accepted_at?: string;
    rejected_by?: string; rejected_at?: string; reason?: string; note?: string} | null;
  source?: Record<string, unknown>; runnable?: boolean; checks?: {name?: string; ok?: boolean;
    message?: string; [key: string]: unknown}[];
  refusals?: {code?: string; message?: string}[]; bindings?: CapsuleBinding[];
  graph_sha256?: string; graph_schema?: string; path?: string; files?: number;
  directories?: number; size_bytes?: number; has_results?: boolean;
};

export type LibraryWheel = {name: string; version?: string; title?: string; path?: string;
  built_at?: string; source?: string; size?: number};
export type LibraryPackage = {name?: string; version?: string; installed?: boolean; source?: string;
  path?: string; sha256?: string; [key: string]: unknown};
export type LibraryStateView = {
  root?: string; store?: string; libraries?: LibraryWheel[]; wheels?: LibraryWheel[] | unknown;
  packages?: LibraryPackage[]; installed?: LibraryPackage[]; synced_at?: string; error?: string;
  active?: string; library?: unknown; library_release?: unknown; state?: unknown;
};
export type LibraryBuildJob = {
  id: string; status: 'queued' | 'running' | 'complete' | 'failed' | 'cancelled' | string;
  name?: string; source?: string; output?: string; error?: string; log?: string;
  started_at?: string; finished_at?: string; cancelable?: boolean; resumable?: boolean;
  phase?: string;
};

export type ExampleGraph = {
  id: string; title: string; description?: string; tags?: string[];
  operators?: number | string[]; assets_ready?: boolean; asset_plan?: string;
  version?: string; graph?: unknown;
};

export type TreeRecord = {
  tree_fp: string; root?: string; title?: string; size?: number;
  updated_at?: string; parameters?: Record<string, unknown>;
  metadata?: Record<string, unknown>; kind?: string; members?: number;
};

export type CatalogueOperator = {
  name: string; library?: string; library_version?: string; title?: string;
  category?: string; description?: string; parameters?: unknown; inputs?: string[];
  outputs?: string[];
};
