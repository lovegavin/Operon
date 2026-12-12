export type Parameter = {
  option_labels?: Record<string, string>;
  group?: 'main' | 'environment' | 'resources' | 'advanced';
  priority?: number;
  path_kind?: 'source' | 'workflow';
  description?: string;
  key: string;
  label: string;
  type: "string" | "number" | "integer" | "list" | "choice" | "boolean" | "json" | "scalar";
  default?: unknown;
  required?: boolean;
  min?: number;
  max?: number;
  step?: number;
  options?: unknown[];
};
export type PluginRefresh = {generation: string; updated: string[]; unchanged: string[]; directory: string; operators: number; readers: number};
/** Synchronous summary returned for a 5.0.0 operator-library bundle. */
export type LibraryInstallResult = {library_version: string; packages: number; descriptors: number; installed: boolean; idempotent?: boolean};
export type PluginOperation = {id: string; status: 'running' | 'complete' | 'failed'; error: string | null; result?: PluginRefresh | LibraryInstallResult};
export type PluginPackage = {name: string; title?: string; version: string; sha256: string; origin?: 'bundled' | 'wheel'; enabled?: boolean; source_managed?: boolean};
export type DependencyState = {running: boolean; deferred?: boolean; entries: {id: string; title: string; status: 'unchecked' | 'checking' | 'installing' | 'passed' | 'failed'; error: string; execution?: {mode: 'shared' | 'isolated'; reason?: string}}[]};
export type PluginState = {generation: string | null; packages: PluginPackage[]; bundled_packages?: PluginPackage[]; inbox?: string;
  library_release?: {version: string; sha256: string; name?: string; installed_at?: string} | null;
  dependencies?: DependencyState;
  source_directories?: {operator: string; reader: string};
  descriptors: {id: string; kind: 'reader' | 'operator'; title: string; distribution: string; localization?: import('./operatorLocalization').OperatorLanguagePack; resources?: {memory_modes: string[]}}[]};
/** One installed operator library, as returned by `GET /api/libraries` (5.1.0). */
export type LibraryRecord = {
  name: string;
  library_name?: string;
  library_version: string;
  sha256: string;
  installed_at: string;
  packages: number;
  descriptors: number;
  operators: number;
  readers: number;
  current?: boolean;
};
export type LibraryList = {libraries: LibraryRecord[]; count: number};
export type Operator = {
  library?: string | null;
  library_version?: string | null;
  localization?: import('./operatorLocalization').OperatorLanguagePack;
  supported_systems?: string[];
  systems_status?: 'inferred' | 'unknown';
  id: string;
  title: string;
  title_aliases?: string[];
  title_parameter?: { key: string; values: Record<string, string> };
  runtime_defaults?: Record<string, unknown>;
  category: string;
  description: string;
  icon?: string | null;
  icon_image?: string | null;
  preview?: { kind: string; caption: string };
  inputs_arity: number | "*";
  outputs: string[];
  output_parameter: string | null;
  resources: {memory_modes: string[]; supports_cuda: boolean};
  parameters: Parameter[];
  contracts?: { version: number; inputs: PortContract[] | null; output: { mode: string } | null };
};
export type ReaderSpec = { id: string; extensions: string[]; contracts: {output: PortContract | null};
  title_aliases?: string[];
  localization?: import('./operatorLocalization').OperatorLanguagePack;
  title?: string; description?: string; category?: string; icon?: string | null; icon_image?: string | null;
  supported_systems?: string[]; systems_status?: 'inferred' | 'unknown';
  parameters?: Parameter[];
  requires_siblings?: string[]; handles_compression?: boolean;
  file_input?: { dims?: string[]; labels?: Record<string, unknown>; compression?: string[]; companions?: string[][] } };
export type Catalog = { schema_version: 1; contract_version?: number; plugin_generation?: string; operators: Operator[]; readers?: ReaderSpec[] };
export type InfoRule = { type?: string | string[]; items?: string | string[]; const?: unknown; enum?: unknown[]; optional?: boolean; min?: number; display?: string };
export type FormatPort = {logical_type: string; representations: string[]; metadata?: Record<string, unknown>};
export type ConversionPlan = {logical_type: string; source: FormatPort; target: FormatPort; representation: string | null; converters: {id: string; version: string; code_sha: string; source: string; target: string}[]};
export type PortContract = {
  data_format?: FormatPort;
  kind?: "form" | "file" | ("form" | "file")[];
  version?: number;
  ndim?: number;
  dims?: string[] | null;
  numeric?: boolean;
  info?: Record<string, InfoRule>;
  labels?: Record<string, string[] | null> | { dim: string; values: string | string[] | null; optional?: boolean }[];
  labels_any?: (string | null)[];
  labels_axis?: { axis: number; values: string | (string | null)[] | null }[];
  parallel?: { dim?: string; fields: string | string[]; allow_label?: boolean }[];
  axis_info?: Record<string, string[]>;
  reader?: string;
  info_open?: boolean;
};
export type ContractCheck = { id: string; source: string; target: string; status: "compatible" | "incompatible" | "unknown"; reasons: string[]; conversion_plan?: ConversionPlan | null; format_unresolved?: boolean };
export type NodeContracts = { inputs: (PortContract | null)[]; outputs: PortContract[] };
export type ContractAnalysis = { version: number; nodes: Record<string, NodeContracts>; edges: ContractCheck[] };
export type DataSource = {
  storage_ref?: import('./storageTypes').StorageInputRef;
  reader?: string;
  location?: TargetRef;
  path: string;
  dims: string[];
  labels: Record<string, unknown>;
  args: Record<string, unknown>;
};
export type ScriptSnapshot = {
  language: 'python' | 'r' | 'c' | 'cpp'; code: string; filename: string; code_sha: string;
  inputs: Record<string, {kind: 'file'; format: string}>; outputs: Record<string, {kind: 'file'; format: string}>;
  parameters_schema: Record<string, unknown>; dependencies: string[];
};
export type GraphNode = {
  context_params?: Record<string, unknown>;
  id: string;
  kind: "source" | "operator" | "route" | "script";
  script?: ScriptSnapshot | null;
  route?: RouteDefinition | null;
  operator?: string | null;
  library?: string | null;
  library_version?: string | null;
  title: string;
  position: { x: number; y: number };
  params: Record<string, unknown>;
  source?: DataSource | null;
  input_count: number;
};
export type GraphEdge = {
  adaptation?: {mode: "auto" | "disabled" | "fixed"; converters: string[]} | null;
  id: string;
  source: string;
  target: string;
  sourceHandle: string;
  targetHandle: string;
};
export type NodePatch = Partial<GraphNode> | ((current: GraphNode) => Partial<GraphNode>);
export type Memory = {
  enabled: boolean;
  auto_spill?: boolean;
  budget_mb?: number;
  process_limit_mb?: number;
  disk_limit_mb?: number;
  keep?: string[];
  [key: string]: unknown;
};
export type Graph = {
  params?: Record<string, unknown>;
  runtime?: Record<string, unknown>;
  manifest_extra?: Record<string, unknown>;
  schema_version: 2;
  name: string;
  base_dir: string;
  nodes: GraphNode[];
  edges: GraphEdge[];
  memory: Memory;
  interface?: RouteInterface | null;
  plugin_lock?: Record<string, {package: string; version: string; sha256: string; code_sha?: string; declaration_sha?: string}>;
};
export type RouteInput = { node_id: string; label: string; contract: PortContract };
export type RouteOutput = RouteInput & { handle: string };
export type RouteInterface = { version: 1; inputs: RouteInput[]; outputs: RouteOutput[] };
export type RouteDefinition = { id: string; version: number; name: string; graph: Graph };
export type LibraryState = { disabled: string[]; hidden: string[] };
export type LibraryAction = "disable" | "enable" | "delete" | "restore";
export type SavedWorkflow = { id: string; version: number; updated_at: string; graph: Graph; parameters_file?: string | null };
export type WorkflowSummary = { id: string; version: number; name: string; updated_at: string; nodes: number; interface: RouteInterface; registered_version: number | null };
export type WorkspaceDocument = { id: string; graph: Graph; viewport?: { x: number; y: number; zoom: number }; workflow_id?: string; workflow_version?: number };
export type Workspace = { schema_version: 1; active_id: string; documents: WorkspaceDocument[]; closed_documents?: WorkspaceDocument[]; panel_widths?: import("./panelLayout").PanelWidths };
export type Artifact = {
  kind?: "form" | "file";
  external_file_bytes?: number;
  artifact_id: string;
  name: string;
  shape: number[];
  dtype: string;
  ram_estimate_bytes: number;
  disk_uri: string | null;
  source_uri?: string | null;
  storage: string;
};
export type RunEvent = {
  event: string;
  time: string;
  name?: string;
  reason?: string;
  index?: number;
  [key: string]: unknown;
};
export type SpillCounts = {
  planned: number;
  emergency: number;
  correction: number;
  final: number;
};
export type Job = {
  // Session/API runs are executed as ephemeral capsules; the job exposes
  // the capsule id so the UI can link the run to its frozen plan.
  capsule?: {id: string; run_id?: string | null; tree?: string | null} | null;
  remote?: {profile_id: string; job_id: string; name: string; workspace: string};
  id: string;
  name: string;
  status: "queued" | "preparing" | "uploading" | "waiting_connection" | "running" | "complete" | "failed" | "cancelled" | "interrupted";
  sync?: {status: "done" | "failed"; files?: number; downloaded?: number; bytes?: number; dir?: string; error?: string; at?: string};
  progress?: {phase: string; completed: number; total: number; percent?: number; bytes_done?: number; bytes_total?: number; current?: string};
  allocation?: Record<string, unknown>;
  children?: unknown[];
  execution_plan?: ExecutionPlan;
  admission?: {status: string; reason?: string; error?: string};
  created_at: string;
  finished_at?: string | null;
  error?: string | null;
  graph?: Graph;
  order?: string[];
  node_owners?: Record<string, string>;
  spill_counts?: SpillCounts;
  summary?: {
    steps: { name: string; export_path: string; figures?: {format: string; path: string; filename: string}[] }[];
    memory_report?: string;
    [key: string]: unknown;
  } | null;
  report?: {
    artifacts: Artifact[];
    budget_bytes: number;
    managed_peak_bytes: number;
    sampled_rss_peak_bytes: number;
    plans: { index: number; mode: string; chunk_bytes?: number }[];
    [key: string]: unknown;
  } | null;
};
export type Preview = {
  format?: string;
  files?: {role: string; name: string; bytes: number; downloadable: boolean}[];
  info?: Record<string, unknown>;
  descriptor: Artifact;
  rows: (number | null)[][];
  columns?: string[];
  row_labels?: string[];
  total?: number;
  offset?: number;
  limit?: number;
  points: (number | null)[][];
};
export type Bootstrap = {
  preferences?: import('./preferences').UiPreferences;
  system?: string;
  automatic_memory_fraction?: number;
  automatic_memory_budget_bytes?: number | null;
  agent_config?: {command: string; args: string[]};
  desktop?: boolean;
  token: string;
  catalog: Catalog;
  demo: Graph;
  history: Job[];
  upload_limit_mb: number | null;
  studio?: {version?: string; build?: string; display?: string};
};

export type RemoteProfile = {id?: string; name: string; host: string; port: number; username: string;
  auth: 'password' | 'key' | 'agent'; key_path: string; python: string; app_dir: string; workspace: string;
  mode: 'exec' | 'shell'; menu_choice: string; environment?: 'managed' | 'existing'; managed_root?: string};
export type RemoteInfo = {catalog: Catalog; history?: Job[]; system: string; version: string; python: string;
  workspace: string; automatic_memory_budget_bytes: number; automatic_memory_fraction: number; tools?: Record<string, boolean>;
  dependencies?: DependencyState;
  library_check?: RemoteLibraryCheck;
  handshake?: {version: number; server_id: string; catalog_digest: string; dependency_revision: string; capabilities: string[]; operator_protocol: number}};
export type RemoteStatus = {profile: RemoteProfile; fingerprint?: string; connected: boolean; info?: RemoteInfo};
export type RemoteLibraryEntry = {id: string; kind: string; title?: string};
export type RemoteLibraryCheck = {error?: string; local_revision?: string; remote_revision?: string; supported?: boolean;
  missing_count?: number; changed_count?: number; replacement_required?: boolean;
  build?: {local: string; remote: string; matches: boolean};
  packages?: {name: string; version: string; remote_version: string | null;
    missing: RemoteLibraryEntry[]; disabled: RemoteLibraryEntry[]; changed?: RemoteLibraryEntry[];
    replaces: number; selectable: boolean; reason?: string | null}[]};
export type RemoteLibraryPlan = {install: string[]; remove: string[]; blocked: {name: string; reason?: string | null}[];
  supported?: boolean; removal_supported?: boolean};
export type RemoteLibraryOperation = {status: 'idle' | 'running' | 'complete' | 'failed'; phase?: string;
  package?: string; index?: number; total?: number; bytes_done?: number; bytes_total?: number;
  error?: string; result?: RemoteLibraryCheck; removed?: string[]; installed?: string[]; blocked?: {name: string; reason?: string | null}[]};
export type RemoteListing = {path: string; parent: string; next_offset: number | null;
  entries: {name: string; path: string; directory: boolean; bytes: number; modified: number}[]};
export type TargetRef = {kind: 'local'} | {kind: 'ssh'; profile_id: string};
export type ExecutionConfig = {
  kind: 'local' | 'ssh'; profile_id?: string; mode?: 'manual' | 'auto';
  node_targets?: Record<string, TargetRef>; file_locations?: Record<string, TargetRef>;
  eligible_targets?: TargetRef[]; max_parallel_tasks?: number; node?: string;
};
export type ExecutionPlan = {mode: 'manual' | 'auto';
  units: {id: string; node_ids: string[]; target: TargetRef; reason: string; estimated_bytes?: number}[];
  transfers: unknown[]; warnings: string[]};
export type ExecutionResources = {targets: {target: TargetRef; name: string; capacity_bytes: number;
  reserved_bytes: number; available_bytes: number; active_jobs: number; queued_jobs: number;
  cpu_capacity: number; cpu_reserved: number}[]};
export type NodeSlurmNode = {name: string; partition: string; available: boolean; state: string;
  cpus: number; memory_mb: number; gres: string;
  cpus_idle?: number | null; mem_free_mb?: number | null; env_ready?: boolean | null;
  score?: number; rank?: number; selectable?: boolean; reason?: string};
export type NodeCapacity = {target: string; kind: 'local' | 'ssh'; name: string; host: string; platform: string;
  connected: boolean; available: boolean; error?: string; cpu_count: number; load: number | null;
  memory: {total_bytes: number; available_bytes: number}; disk: {total_bytes: number; free_bytes: number};
  gpus: number; score: number; rank?: number; selectable?: boolean; reason?: string;
  slurm: {available: boolean; nodes: NodeSlurmNode[]; idle: number}};
export type BrowseRemote = (current: string, onSelected: (path: string, source?: DataSource, location?: TargetRef) => void, source?: boolean, target?: TargetRef, reader?: string) => void;

export type LargeResourceDownload = {url: string; name?: string; dest?: string; size?: number; sha256?: string};
export type LargeResourceUnit = {
  name: string; target?: string; title?: string; state?: string;
  source?: string | null; receipt?: boolean;
};
export type LargeResourceFileEntry = {
  name: string; present?: boolean; size_mb?: number; linked?: boolean;
  target?: string; mode?: string;
};
export type LargeResourceComponent = {
  name: string; path?: string; mode?: string; kind?: string; bytes?: number;
  url?: string | null; note?: string; state?: string; linked?: boolean;
  files?: LargeResourceFileEntry[]; missing?: string[]; size_mb?: number;
  downloadable?: string[]; undownloadable?: string[]; download_supported?: boolean;
  files_present?: string[]; files_missing?: string[]; source?: string;
  rsync?: { url?: string; note?: string; target?: string } | null;
};
export type LargeResource = {
  id: string; title?: string; kind?: string; env?: string | null; root?: string | null;
  present?: boolean; status?: string; missing?: string[]; files?: string[];
  linked?: boolean; source?: string | null; mode?: string | null; size_bytes?: number;
  expected_files?: string[]; link_roots?: string[]; used_by?: string[]; environments?: string[];
  downloads?: LargeResourceDownload[]; state?: string; link_unit?: string;
  link_target?: string | null; root_linked?: boolean; root_target?: string | null;
  official_root?: string;
  components?: LargeResourceComponent[];
  units?: LargeResourceUnit[];
  link_root?: string;
};
export type LargeResourceOperation = {id: string; name?: string; kind?: string; status: string;
  error?: string | null; started_at?: string; finished_at?: string | null; mode?: string | null;
  root?: string | null; source?: string | null; completed_bytes?: number; planned_bytes?: number;
  downloaded_bytes?: number | null; indeterminate?: boolean; percent?: number | null;
  unit?: string; phase?: string; current?: string};
export type LargeResourceCancelAnswer = {cancelled?: boolean; completed?: boolean; status?: string;
  id?: string; name?: string};
export type LargeResourceSnapshot = {library?: {version?: string; tag?: string; release?: string};
  library_root?: string; resources: LargeResource[]; operations: LargeResourceOperation[]};
export type LargeResourceLinkResult = {id: string; status: string; mode?: string; source?: string;
  root?: string; files?: string[]; operation?: string};
export interface LocalListingEntry {
  name: string;
  path: string;
  directory: boolean;
  bytes?: number;
}

export interface LocalListing {
  path: string;
  parent?: string;
  roots?: string[];
  entries: LocalListingEntry[];
}

