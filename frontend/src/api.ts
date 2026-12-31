import {t} from './i18n';
import {importErrorMessage} from './importError';
import type { Bootstrap, Graph, Job, Preview, ContractAnalysis, Workspace, SavedWorkflow, WorkflowSummary, RouteDefinition, DataSource } from "./types";
import type { LibraryState, LibraryAction } from "./types";
import type {StorageBrowseRequest, StorageEntry, StoragePage, StoragePreview, StorageRef} from './storageTypes';
import {authHeaders, clearSessionToken, hasSessionToken, sessionToken, setSessionToken} from './session';

export type Readiness = {
  status: 'ready' | 'blocked'; fingerprint: string; checked_at: string;
  blocked: {target: string; id: string | null; status: string; message: string}[];
  scope?: 'dependencies' | 'preflight'; dependencies_cached?: boolean; unresolved_sources?: string[];
};
export type CheckFeedback = {signature: string; readiness?: Readiness; error?: string};
export type StudioVersion = {version: string; build: string; display: string};
export type RouteCollectionImport = {count: number; names: string[]; failed: {name: string; error: string}[]};
export type RouteCollectionSummary = {name: string; slug: string; imported_at: string; count: number};

export type EnvironmentProgress = {phase?: string; bytes?: number; files?: number; updated_at?: number; started_at?: string;
  error?: string; expected_bytes?: number; queue_position?: number};
export type EnvironmentStatus = {
  name: string; python: string; spec_sha256: string; interpreter: string; location: string;
  imports: string[];
  status: 'missing' | 'queued' | 'stale' | 'ready' | 'incomplete' | 'failed'
    | 'installing' | 'cancelled';
  error: string; used_by: string[];
  title?: string; notes?: string; size_bytes?: number; python_version?: string; updated_at?: string;
  used_by_count?: number;
  progress?: EnvironmentProgress | null;
  expected_bytes?: number;
  queue_position?: number;
};
export type EnvironmentJob = {
  id: string; name: string; status: 'running' | 'complete' | 'failed' | 'cancelled'; cancelable?: boolean;
  error: string | null; started_at: string; finished_at: string | null;
  phase?: string; bytes?: number; files?: number; detail?: string; updated_at?: number;
};
export type RemotePoolJob = {id: string; status?: string; title?: string; updated_at?: string};
export type RemotePool = {
  available?: boolean; unsupported?: boolean; error?: string; running?: boolean;
  version?: string; implementation?: string; closing?: boolean; sessions?: number;
  owner?: {pid?: number}; active_count?: number; active_jobs?: RemotePoolJob[];
  workspaces?: {workspace_id?: string; root?: string; jobs?: number; running?: number}[];
};
export type RemoteEnvironmentProgress = {
  phase?: string; detail?: string; bytes?: number; files?: number; pid?: number;
  updated_at?: string;
};

export type RemoteEnvironment = {
  name?: string; python?: string; status?: string; imports?: string[]; used_by?: string[];
  interpreter?: string; location?: string; error?: string;
  progress?: RemoteEnvironmentProgress | null;
  operator_count?: number;
};

export type RemoteEnvironments = {
  root?: string | null; source?: string | null;
  environments?: Record<string, RemoteEnvironment>;
  running?: Record<string, {phase?: string; started_at?: string}>;
  error?: string; started?: string[]; dependencies?: boolean;
};

export type PoolStatus = {
  location: string;
  instance: {version?: string; implementation?: string; address?: number[]; pid?: number; closing: boolean};
  workspaces: {root: string; code_root?: string; jobs: number}[];
  active: {id: string; status: string; title: string; updated_at?: string; workspace: string}[];
  remotes: {profile: {id: string; name: string; host: string}; connected: boolean;
    info?: {build?: {application?: {version?: string}}; library_check?: {replacement_required?: boolean}} | null;
    pool?: RemotePool | null}[];
};
export type EnvironmentSnapshot = {
  root: string; manifest: {path: string; present: boolean};
  environments: Record<string, EnvironmentStatus>; operations: EnvironmentJob[];
};


const base =
  (import.meta as ImportMeta & { env: { VITE_API_BASE?: string } }).env
    .VITE_API_BASE || "";
/**
 * Every local HTTP request carries the UI bearer token. Bulk and binary routes
 * call fetch directly, so they go through this wrapper instead of repeating
 * the header (no cookie, no storage).
 */
function apiFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
  return fetch(input, {
    ...init,
    headers: {...authHeaders(), ...(init.headers as Record<string, string> | undefined)},
  });
}
let token = "";
let tokenRefresh: Promise<boolean> | null = null;
/**
 * A desktop restart rotates the session token, so an already open page keeps sending the old one
 * and every write answers 403 `本地会话已更新，请刷新页面。`. Re-read bootstrap once and retry so a
 * restart no longer looks like a dead button.
 */
async function refreshSessionToken(): Promise<boolean> {
  if (!tokenRefresh) {
    tokenRefresh = (async (): Promise<boolean> => {
      try {
        const response = await apiFetch(base + "/api/bootstrap");
        if (!response.ok) return false;
        const value = (await response.json()) as {token?: unknown};
        if (typeof value.token !== "string" || !value.token) return false;
        token = value.token;
        return true;
      } catch {
        return false;
      }
    })().then(result => {
      tokenRefresh = null;
      return result;
    }, () => {
      tokenRefresh = null;
      return false;
    });
  }
  return tokenRefresh;
}
let workspaceWrite: Promise<unknown> = Promise.resolve();
let preferencesWrite: Promise<unknown> = Promise.resolve();
/** FastAPI error payloads use either `detail` or `message`; validation details may be a list. */
function responseText(value: unknown) {
  if (!value || typeof value !== "object") return "";
  const record = value as {message?: unknown; detail?: unknown};
  if (typeof record.message === "string" && record.message.trim()) return record.message;
  if (typeof record.detail === "string") return record.detail;
  if (Array.isArray(record.detail)) return record.detail
    .map(item => typeof item === "string" ? item : (item as {msg?: string} | null)?.msg || "")
    .filter(Boolean).join("；");
  return "";
}
export class ApiError extends Error {
  constructor(
    message: string,
    public nodeId?: string,
    public status?: number,
    public code?: string,
    public details?: {fingerprint?: string; changed?: boolean},
  ) {
    super(message);
  }
}
export async function request<T>(path: string, body?: unknown,
  options: {signal?: AbortSignal; storageSession?: string; timeoutMs?: number; method?: 'GET' | 'POST' | 'PATCH' | 'DELETE'} = {}): Promise<T> {
  const send = () => apiFetch(base + path, {
    method: options.method ?? (body === undefined ? "GET" : "POST"),
    headers: {
      ...(token ? { "X-Studio-Token": token } : {}),
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      ...(options.storageSession ? {'X-OperonSI-Storage-Session': options.storageSession} : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: options.signal ?? (options.timeoutMs ? AbortSignal.timeout(options.timeoutMs) : undefined),
  });
  let response = await send();
  // A rotated session token is the one transport failure worth retrying transparently.
  if ((response.status === 401 || response.status === 403) && await refreshSessionToken()) {
    response = await send();
  }
  let value;
  try {
    value = await response.json();
  } catch {
    throw new ApiError(t("本地服务未返回有效响应，请确认服务已启动。"));
  }
  if (!response.ok) {
    if (response.status === 401 && path !== "/api/login") {
      clearSessionToken();
      if (typeof window !== "undefined") window.dispatchEvent(new Event("operonsi:unauthorized"));
    }
    const details = Array.isArray(value.detail)
      ? value.detail.map((d: { msg: string }) => d.msg).join("；")
      : value.detail;
    throw new ApiError(
      importErrorMessage(value) || details || t("操作未完成，请重试。"),
      value.node_id,
      response.status,
      value.code,
      value,
    );
  }
  return value as T;
}
/** 5.1.0 install/delete rejections carry a structured `error` payload; surface its details. */
export async function requestFile(path: string, signal?: AbortSignal): Promise<Blob> {
  const response = await apiFetch(base + path, {headers: token ? {'X-Studio-Token': token} : {}, signal});
  if (!response.ok) {
    const value = await response.json().catch(() => ({}));
    throw new ApiError(responseText(value) || t('操作未完成，请重试。'), undefined, response.status, value.code, value);
  }
  return response.blob();
}

function libraryFailure(value: unknown, fallback: string) {
  const error = value && typeof value === 'object'
    ? (value as {error?: {code?: string; message?: string; conflicts?: {kind: string; id: string; library: string}[]}}).error
    : undefined;
  if (error?.code === 'library_conflict' && error.conflicts?.length) {
    return t('算子库包含冲突：{details}', {
      details: error.conflicts.map(item => `${item.kind} ${item.id}（${item.library}）`).join('、'),
    });
  }
  if (error?.code === 'library_in_use') return t('算子库仍被路线或任务引用，无法删除。');
  return error?.message || responseText(value) || fallback;
}

export const api = {
  catalogIfChanged: (generation?: string, timeoutMs?: number) => request<Bootstrap['catalog'] | null>(`/api/operators${generation ? '?generation=' + encodeURIComponent(generation) : ''}`, undefined, timeoutMs ? {timeoutMs} : undefined),
  inspectScript: (payload: {filename: string; code: string; script?: import('./types').ScriptSnapshot}) => request<{script: import('./types').ScriptSnapshot; candidates: {name: string; line: number; schema: Record<string, unknown>}[]}>('/api/scripts/inspect', payload),
  extractScript: (payload: {script: import('./types').ScriptSnapshot; names: string[]}) => request<{script: import('./types').ScriptSnapshot; values: Record<string, unknown>; bindings: unknown}>('/api/scripts/extract', payload),
  publishScript: (payload: {script: import('./types').ScriptSnapshot; operator_id: string; title: string; category: string; version?: string}) => request<{id: string; catalog: Bootstrap['catalog']}>('/api/scripts/publish', payload),
  operatorSource: (id: string) => request<{available: boolean; code?: string; filename?: string; reason?: string}>(`/api/operators/${encodeURIComponent(id)}/source`),
  prepareEnvironment: (graph: Graph) => request<{readiness: Readiness}>('/api/prepare-environment', graph),
  checkEnvironment: (graph: Graph) => request<{readiness: Readiness}>('/api/check-environment', graph),
  environments: () => request<EnvironmentSnapshot>('/api/environments'),
  prepareEnvironments: (names?: string[]) => request<EnvironmentSnapshot & {prepared: {name: string; job: string; status: string}[]}>('/api/environments/prepare', names ? {names} : {}),
  remoteEnvironmentRetry: (key: string, name: string) => request<EnvironmentSnapshot & {job: string}>(`/api/remote/${encodeURIComponent(key)}/environments/${encodeURIComponent(name)}/retry`, {}),
  retryEnvironment: (name: string) => request<EnvironmentSnapshot & {job: string}>(`/api/environments/${encodeURIComponent(name)}/retry`, {}),
  environmentLog: (name: string, limit = 200) => request<{name: string; text: string}>(`/api/environments/${encodeURIComponent(name)}/log?limit=${limit}`),
  cancelEnvironment: (name: string) => request<EnvironmentSnapshot & {cancelled: boolean; job: string}>(`/api/environments/${encodeURIComponent(name)}/cancel`, {}),
  version: () => request<StudioVersion>('/api/version'),
  pool: () => request<PoolStatus>('/api/pool'),
  stopPool: (force = false) =>
    request<{stopped: boolean; forced?: boolean; busy?: boolean; error?: string}>('/api/pool/stop', {force}),
  remotePoolStop: (id: string, force = false) =>
    request<{stopped: boolean; forced?: boolean; busy?: boolean; error?: string}>(
      `/api/remote/${encodeURIComponent(id)}/pool/stop`, {force}),
  remoteEnvironments: (id: string) =>
    request<RemoteEnvironments>(`/api/remote/${encodeURIComponent(id)}/environments`),
  remotePrepareEnvironments: (id: string, names?: string[], dependencies = false, force = false) =>
    request<RemoteEnvironments>(`/api/remote/${encodeURIComponent(id)}/environments/prepare`,
      {names, dependencies, force}),
  remoteEnvironmentDependencyDownload: (id: string, name: string, kind: string, requirement: string) =>
    request<RemoteEnvironments>(`/api/remote/${encodeURIComponent(id)}/environments/${encodeURIComponent(name)}/dependencies/download`,
      {kind, name: requirement}),
  remoteCancelEnvironment: (id: string, name: string) =>
    request<RemoteEnvironments & {cancelled?: boolean; stopped?: boolean}>(
      `/api/remote/${encodeURIComponent(id)}/environments/${encodeURIComponent(name)}/cancel`, {}),
  remoteEnvironmentLog: (id: string, name: string, limit = 400) =>
    request<{name: string; text: string}>(
      `/api/remote/${encodeURIComponent(id)}/environments/${encodeURIComponent(name)}/log?limit=${limit}`),
  remoteResources: (id: string) =>
    request<import('./types').LargeResourceSnapshot>(`/api/remote/${encodeURIComponent(id)}/resources`),
  remoteLinkResource: (id: string, name: string, source: string, replace = false, unit = '') =>
    request<import('./types').LargeResourceLinkResult>(
      `/api/remote/${encodeURIComponent(id)}/resources/${encodeURIComponent(name)}/link`,
      {source, replace, unit}),
  remoteUnlinkResource: (id: string, name: string, unit = '') =>
    request<import('./types').LargeResourceLinkResult>(
      `/api/remote/${encodeURIComponent(id)}/resources/${encodeURIComponent(name)}/link` +
      (unit ? `?unit=${encodeURIComponent(unit)}` : ''),
      undefined, {method: 'DELETE'}),

  preferences: () => request<import('./preferences').UiPreferences>('/api/preferences'),
  savePreferences: (value: Partial<import('./preferences').UiPreferences>, initialize = false) => {
    // Keep responses in edit order when users switch settings sections quickly.
    const result = preferencesWrite.catch(() => {}).then(() => request<import('./preferences').UiPreferences>(`/api/preferences?initialize=${initialize}`, value));
    preferencesWrite = result;
    return result;
  },
  viewers: (refresh = false) => request<import('./viewerTypes').ViewerCatalog>(`/api/v1/viewers?refresh=${refresh}`),
  configureViewer: (id: string, executable: string | null) => request<import('./viewerTypes').ViewerCatalog>(`/api/v1/viewers/${encodeURIComponent(id)}/configure`, {executable}),
  defaultViewer: (extension: string, viewer: string | null) => request<import('./viewerTypes').ViewerCatalog>('/api/v1/viewers/default', {extension, viewer}),
  artifactViewers: (job: string, artifact: string, role: string) => request<import('./viewerTypes').ViewerOptions>(`/api/v1/jobs/${encodeURIComponent(job)}/artifacts/${encodeURIComponent(artifact)}/viewers?role=${encodeURIComponent(role)}`),
  openViewer: (job: string, artifact: string, role: string, viewer?: string) => request<{status: string; mode: string; path: string}>(`/api/v1/jobs/${encodeURIComponent(job)}/artifacts/${encodeURIComponent(artifact)}/open-viewer`, {role, viewer}),
  prepareViewer: (job: string, artifact: string, role: string) => request<{path: string}>(`/api/v1/jobs/${encodeURIComponent(job)}/artifacts/${encodeURIComponent(artifact)}/prepare-viewer`, {role}),
  executionPlan: (graph: Graph) => request<import('./types').ExecutionPlan>('/api/execution/plan', graph),
  executionResources: () => request<import('./types').ExecutionResources>('/api/execution/resources'),
  nodes: (refresh = false) => request<import('./types').NodeCapacity[]>('/api/nodes' + (refresh ? '?refresh=1' : '')),
  remoteStatus: () => request<import('./types').RemoteStatus[]>('/api/remote'),
  saveRemote: (profile: import('./types').RemoteProfile) => request<import('./types').RemoteProfile>('/api/remote/profiles', profile),
  connectRemote: (id: string, credentials: {password?: string; passphrase?: string}) => request<import('./types').RemoteInfo>(`/api/remote/${id}/connect`, credentials),
  installRemote: (id: string, credentials: {password?: string; passphrase?: string}, force = false) => request<{status: string; started?: boolean}>(`/api/remote/${id}/install`, {...credentials, force}),
  refreshRemote: (id: string) => request<import('./types').RemoteInfo>(`/api/remote/${id}/refresh`, {}),
  checkRemoteLibrary: (id: string) => request<import('./types').RemoteLibraryCheck>(`/api/remote/${id}/library/check`, {}),
  installRemoteLibrary: (id: string, payload: {packages: string[]; local_revision: string; remote_revision: string}) =>
    request<import('./types').RemoteLibraryOperation>(`/api/remote/${id}/library/install`, payload),
  remoteLibraryStatus: (id: string) => request<import('./types').RemoteLibraryOperation>(`/api/remote/${id}/library/status`),
  remoteLibraryPlan: (id: string) => request<import('./types').RemoteLibraryPlan>(`/api/remote/${id}/library/plan`),
  syncRemoteLibrary: (id: string) => request<import('./types').RemoteLibraryOperation>(`/api/remote/${id}/library/sync`, {}),
  remoteSetup: (id: string) => request<{running: boolean; lines: string[]; error: string; code?: string; fingerprint?: string; changed?: boolean}>(`/api/remote/${id}/setup`),
  trustRemote: (id: string, fingerprint: string) => request(`/api/remote/${id}/trust`, {fingerprint}),
  disconnectRemote: (id: string) => request(`/api/remote/${id}/disconnect`, {}),
  removeRemote: (id: string) => request(`/api/remote/${id}/remove`, {}),
  browsePath: (path: string, files = true) =>
    request<import('./types').LocalListing>('/api/browse', {path, files}),
  browseRemote: (id: string, path: string, offset = 0, hidden = false) => request<import('./types').RemoteListing>(`/api/remote/${id}/browse`, {path, offset, hidden}),
  largeResources: () => request<import('./types').LargeResourceSnapshot>('/api/resources'),
  largeResourceLink: (name: string, source: string, replace = false, unit = '') =>
    request<import('./types').LargeResourceLinkResult>(`/api/resources/${encodeURIComponent(name)}/link`,
      {source, replace, unit}),
  largeResourceUnlink: (name: string, unit = '') =>
    request<import('./types').LargeResourceLinkResult>(`/api/resources/${encodeURIComponent(name)}/link` +
      (unit ? `?unit=${encodeURIComponent(unit)}` : ''), undefined, {method: 'DELETE'}),
  largeResourceDownload: (name: string, root = '', overwrite = false, unit = '') =>
    request<import('./types').LargeResourceLinkResult>(
      `/api/resources/${encodeURIComponent(name)}/download`, {root, overwrite, unit}),
  remoteResourceDownload: (id: string, name: string, root = '', overwrite = false, unit = '') =>
    request<import('./types').LargeResourceLinkResult>(
      `/api/remote/${encodeURIComponent(id)}/resources/${encodeURIComponent(name)}/download`,
      {root, overwrite, unit}),
  largeResourceCancel: (name: string) =>
    request<import('./types').LargeResourceCancelAnswer>(
      `/api/resources/${encodeURIComponent(name)}/cancel`, {}),
  remoteResourceCancel: (id: string, name: string) =>
    request<import('./types').LargeResourceCancelAnswer>(
      `/api/remote/${encodeURIComponent(id)}/resources/${encodeURIComponent(name)}/cancel`, {}),
  environmentDependencyDownload: (name: string, kind: string, dependency: string) =>
    request<{environment: string; kind: string; requirement: string; status: string}>(
      `/api/environments/${encodeURIComponent(name)}/dependencies/download`,
      {kind, name: dependency}),
  storageRoots: (signal?: AbortSignal) => request<{roots: StorageRef[]}>('/api/v1/storage/roots', undefined, {signal}),
  browseStorage: (value: StorageBrowseRequest, session: string, signal?: AbortSignal) =>
    request<StoragePage>('/api/v1/storage/browse', value, {storageSession: session, signal}),
  statStorage: (value: StorageRef, session: string, signal?: AbortSignal) =>
    request<StorageEntry>('/api/v1/storage/stat', value, {storageSession: session, signal}),
  previewStorage: (value: StorageRef, session: string, signal?: AbortSignal) =>
    request<StoragePreview>('/api/v1/storage/preview',
      {storage_id: value.storage_id, relative_path: value.relative_path}, {storageSession: session, signal}),
  closeStorageBrowse: (session: string) =>
    request<{closed: number}>('/api/v1/storage/browse/close', {}, {storageSession: session}),
  sourceRemote: (id: string, path: string, reader?: string) => request<{source: DataSource; filename: string; reader: string}>(`/api/remote/${id}/source`, {path, ...(reader ? {reader} : {})}),
  plugins: () => request<import('./types').PluginState>('/api/plugins'),
  refreshPlugins: () => request<import('./types').PluginOperation>('/api/plugins/refresh', {}),
  repairDependencies: () => request<import('./types').PluginOperation>('/api/plugins/dependencies', {}),
  openPluginFolder: (kind: 'operator' | 'reader' | 'extra' = 'operator') => request<{directory: string}>('/api/plugins/open-folder', {kind}),
  pluginOperation: (id: string) => request<import('./types').PluginOperation>(`/api/plugins/operations/${encodeURIComponent(id)}`),
  removePlugin: (name: string) => request<import('./types').PluginOperation>('/api/plugins/remove', {name}),
  managePlugin: (name: string, action: 'enable' | 'disable' | 'restore') => request<import('./types').PluginOperation>('/api/plugins/manage', {name, action}),
  installPlugin: async (file: File): Promise<import('./types').PluginOperation> => {
    const response = await apiFetch(base + '/api/plugins/install?filename=' + encodeURIComponent(file.name), {
      method: 'POST', headers: {'X-Studio-Token': token, 'Content-Type': 'application/octet-stream'}, body: file,
    });
    let result: unknown = null;
    try { result = await response.json(); } catch { result = null; }
    // Keep `detail` verbatim (e.g. the legacy 8.x message) and retain the status so the
    // library panel can tell a rejected bundle from a failed operation.
    if (!response.ok) throw new ApiError(responseText(result) || t("插件安装未完成"), undefined, response.status);
    if (!result || typeof result !== 'object') throw new ApiError(t("插件安装未完成"), undefined, response.status);
    return result as import('./types').PluginOperation;
  },
  libraries: () => request<import('./types').LibraryList>('/api/libraries'),
  /** 5.1.0: install one bundled library and optionally label it (e.g. fork-v0.0.0). */
  installLibrary: async (file: File, _name?: string, _version?: string): Promise<import('./types').LibraryInstallResult> => {
    const body = new FormData();
    body.append('file', file, file.name);
    const response = await apiFetch(base + '/api/libraries/install', {
      method: 'POST', headers: {'X-Studio-Token': token}, body,
    });
    let result: unknown = null;
    try { result = await response.json(); } catch { result = null; }
    if (!response.ok) throw new ApiError(libraryFailure(result, t("算子库安装未完成")), undefined, response.status);
    if (!result || typeof result !== 'object') throw new ApiError(t("算子库安装未完成"), undefined, response.status);
    return result as import('./types').LibraryInstallResult;
  },
  /** `request()` only issues GET/POST, so delete gets its own fetch. */
  deleteLibrary: async (name: string): Promise<{removed: string}> => {
    const response = await apiFetch(base + '/api/libraries/' + encodeURIComponent(name), {
      method: 'DELETE', headers: {'X-Studio-Token': token},
    });
    let result: unknown = null;
    try { result = await response.json(); } catch { result = null; }
    if (!response.ok) throw new ApiError(libraryFailure(result, t("删除算子库未完成")), undefined, response.status);
    return (result || {removed: name}) as {removed: string};
  },
  routeCollections: () => request<{collections: RouteCollectionSummary[]; count: number}>('/api/route-collections'),
  deleteRouteCollection: async (slug: string): Promise<{collection: string; removed: number; routes: string[]}> => {
    const response = await apiFetch(base + '/api/route-collections/' + encodeURIComponent(slug), {
      method: 'DELETE', headers: {'X-Studio-Token': token},
    });
    let result: unknown = null;
    try { result = await response.json(); } catch { result = null; }
    if (!response.ok) throw new ApiError(libraryFailure(result, t("卸载路线库未完成")), undefined, response.status);
    return (result || {collection: slug, removed: 0, routes: []}) as {collection: string; removed: number; routes: string[]};
  },
  agent: <T,>(path: string, body?: unknown) => request<T>("/api/agent" + path, body),
  catalog: (timeoutMs?: number) => request<Bootstrap["catalog"]>("/api/operators", undefined, timeoutMs ? {timeoutMs} : undefined),
  workspace: () => request<Workspace | null>("/api/workspace"),
  saveWorkspace: (workspace: Workspace) => {
    workspaceWrite = workspaceWrite.catch(() => undefined).then(() => request<{saved: boolean}>("/api/workspace", workspace));
    return workspaceWrite;
  },
  workflows: () => request<WorkflowSummary[]>("/api/workflows"),
  workflow: (id: string) => request<SavedWorkflow>(`/api/workflows/${encodeURIComponent(id)}`),
  prepareWorkflow: (graph: Graph) => request<Graph>("/api/workflows/prepare", graph),
  exportWorkflow: async (graph: Graph, format: 'bundle' | 'yaml' = 'bundle'): Promise<Blob> => {
    const response = await apiFetch(base + (format === 'yaml' ? '/api/workflows/export-yaml' : '/api/workflows/export'), {
      method: 'POST', headers: {'X-Studio-Token': token, 'Content-Type': 'application/json'}, body: JSON.stringify(graph),
    });
    if (!response.ok) {
      const value = await response.json();
      throw new ApiError(value.message || value.detail || t("路线导出失败"));
    }
    return response.blob();
  },
  importWorkflow: async (file: File): Promise<Graph> => {
    const response = await apiFetch(base + '/api/workflows/import', {
      method: 'POST', headers: {'X-Studio-Token': token, 'Content-Type': 'application/zip'}, body: file,
    });
    const value = await response.json();
    if (!response.ok) throw new ApiError(value.message || value.detail || t("路线导入失败"));
    return value;
  },
  saveWorkflow: (graph: Graph, id?: string, expected_version?: number) => request<SavedWorkflow>("/api/workflows/save", {graph, id, expected_version}),
  importRouteArchive: async (file: File): Promise<{routes: RouteDefinition[]; failed: {name: string; error: string}[]}> => {
    const response = await apiFetch(base + '/api/routes/import-archive', {
      method: 'POST', headers: {'X-Studio-Token': token, 'Content-Type': 'application/zip'}, body: file,
    });
    const value = await response.json();
    if (!response.ok) throw new ApiError(value.message || value.detail || t("路线包导入失败"));
    return value;
  },
  /** 5.0.0 route-library collection: multipart field `file`. */
  importRouteCollection: async (file: File): Promise<RouteCollectionImport> => {
    const body = new FormData();
    body.append('file', file, file.name);
    const response = await apiFetch(base + '/api/routes/import-collection', {
      method: 'POST', headers: {'X-Studio-Token': token}, body,
    });
    let value: unknown = null;
    try { value = await response.json(); } catch { value = null; }
    if (!response.ok) {
      const code = (value as {code?: string} | null)?.code;
      // Pin mismatches name the operator and the expected/actual code_sha: surface verbatim.
      throw new ApiError(responseText(value) || t("路线库导入失败"), undefined, response.status, code);
    }
    const record = (value || {}) as {count?: unknown; routes?: unknown; failed?: unknown};
    const rawRoutes = Array.isArray(record.routes) ? record.routes : [];
    const names = rawRoutes
      .map(item => typeof item === 'string' ? item : String((item as {name?: unknown} | null)?.name ?? ''))
      .filter(Boolean);
    const failed = (Array.isArray(record.failed) ? record.failed : []).map(item => ({
      name: String((item as {name?: unknown} | null)?.name ?? ''),
      error: String((item as {error?: unknown} | null)?.error ?? ''),
    }));
    return {count: typeof record.count === 'number' ? record.count : names.length, names, failed};
  },
  routes: (timeoutMs?: number) => request<RouteDefinition[]>("/api/routes", undefined, timeoutMs ? {timeoutMs} : undefined),
  invalidRoutes: (timeoutMs?: number) => request<{file: string; error: string}[]>("/api/routes/invalid", undefined, timeoutMs ? {timeoutMs} : undefined),
  libraryState: (timeoutMs?: number) => request<LibraryState>("/api/library/state", undefined, timeoutMs ? {timeoutMs} : undefined),
  manageLibrary: (key: string, action: LibraryAction) => request<{routes: RouteDefinition[]; state: LibraryState}>("/api/library/manage", {key, action}),
  registerRoutes: (workflow_ids: string[]) => request<RouteDefinition[]>("/api/routes/register", {workflow_ids}),
  bootstrap: async () => {
    const data = await request<Bootstrap>("/api/bootstrap");
    token = data.token;
    return data;
  },
  /** Exchange account credentials for a short-lived bearer token (memory only). */
  login: async (username: string, password: string) => {
    const data = await request<{token: string; role: string; expires_at: string}>(
      "/api/login", {username, password});
    setSessionToken(data.token);
    return data;
  },
  logout: async () => {
    try {
      await request<{ok: boolean}>("/api/logout", {});
    } finally {
      clearSessionToken();
    }
  },
  validate: (graph: Graph) =>
    request<{ valid: boolean; order: string[]; contracts: ContractAnalysis; readiness: Readiness }>("/api/validate", graph),
  contracts: (graph: Graph) => request<ContractAnalysis>("/api/contracts", graph),
  export: (graph: Graph) =>
    request<{ yaml: string; order: string[] }>("/api/export", graph),
  import: (text: string, base_dir: string) =>
    request<Graph>("/api/import", { text, base_dir }),
  run: (graph: Graph) => request<Job>("/api/jobs", graph),
  history: () => request<Job[]>("/api/jobs"),
  job: (id: string) => request<Job>(`/api/jobs/${encodeURIComponent(id)}`),
  cancel: (id: string) =>
    request<Job>(`/api/jobs/${encodeURIComponent(id)}/cancel`, {}),
  preview: (id: string, artifact: string) =>
    request<Preview>(
      `/api/jobs/${encodeURIComponent(id)}/artifacts/${encodeURIComponent(artifact)}/preview`,
    ),
  step: (id: string, index: number) =>
    request<Record<string, unknown>>(
      `/api/jobs/${encodeURIComponent(id)}/exports/${index}`,
    ),
  /** Events and download links are plain browser GETs: pass the same token as a query parameter. */
  url: (path: string) => base + path + (hasSessionToken()
    ? `${path.includes('?') ? '&' : '?'}token=${encodeURIComponent(sessionToken())}`
    : ''),
  uploadFiles: async (files: File[], base_dir: string, reader?: string) => {
    const batch = await request<{ id: string }>("/api/assets/batches", {filenames: files.map(file => file.name), ...(reader ? {reader} : {})});
    try {
      for (const file of files) await api.upload(file, batch.id);
      return await request<{source: DataSource; filename: string; reader: string; files: string[]}>(
        `/api/assets/batches/${batch.id}/complete`, {base_dir});
    } catch (error) {
      await request(`/api/assets/batches/${batch.id}/cancel`, {}).catch(() => undefined);
      throw error;
    }
  },
  uploadReference: async (file: File, baseDir: string) => {
    const response = await apiFetch(`${base}/api/assets/reference?filename=${encodeURIComponent(file.name)}&base_dir=${encodeURIComponent(baseDir)}`, {
      method: 'POST', headers: {'Content-Type': 'application/octet-stream', 'X-Studio-Token': token}, body: file,
    });
    const value = await response.json();
    if (!response.ok) throw new ApiError(value.message || value.detail || t("文件导入失败。"));
    return value as {path: string; bytes: number};
  },
  upload: async (file: File, batch?: string) => {
    const response = await apiFetch(
      `${base}/api/assets?filename=${encodeURIComponent(file.name)}${batch ? `&batch=${encodeURIComponent(batch)}` : ''}`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/octet-stream",
          "X-Studio-Token": token,
        },
        body: file,
      },
    );
    const value = await response.json();
    if (!response.ok)
      throw new ApiError(value.message || value.detail || t("上传失败。"));
    return value as { path: string; filename: string; bytes: number };
  },
};
export function downloadText(
  name: string,
  text: string,
  type = "application/json",
) {
  downloadBlob(name, new Blob([text], {type}));
}
export function downloadBlob(name: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

/** Studio console endpoints (src/web/studio_api.py). Kept here so the token stays private. */
export async function studioFetch<T>(path: string, options: {method?: 'GET' | 'POST' | 'PATCH' | 'DELETE'; body?: unknown; raw?: Blob; headers?: Record<string, string>} = {}): Promise<T> {
  const headers: Record<string, string> = {...(options.headers || {})};
  if (token) headers['X-Studio-Token'] = token;
  let body: BodyInit | undefined;
  if (options.raw !== undefined) {
    body = options.raw;
    if (!headers['Content-Type']) headers['Content-Type'] = 'application/octet-stream';
  } else if (options.body !== undefined) {
    body = JSON.stringify(options.body);
    headers['Content-Type'] = 'application/json';
  }
  const response = await apiFetch(base + path, {method: options.method || 'GET', headers, body});
  let value: unknown = null;
  try { value = await response.json(); } catch { value = null; }
  if (!response.ok) {
    // A revoked studio token must also drop the cached role (the identity probe
    // itself is excluded so an anonymous session cannot loop on its own 401).
    if (response.status === 401 && !path.endsWith('/identity') && typeof window !== 'undefined') {
      window.dispatchEvent(new Event('operonsi:unauthorized'));
    }
    const message = (value && typeof value === 'object' && ('message' in value || 'detail' in value))
      ? String((value as {message?: string; detail?: string}).message || (value as {detail?: string}).detail)
      : t('请求未完成');
    throw new ApiError(message, undefined, response.status);
  }
  return value as T;
}

export async function studioFetchBlob(path: string): Promise<Blob> {
  const response = await apiFetch(base + path, {headers: token ? {'X-Studio-Token': token} : {}});
  if (!response.ok) {
    let value: unknown = null;
    try { value = await response.json(); } catch { value = null; }
    const detail = value && typeof value === 'object' ? String((value as {detail?: string}).detail || '') : '';
    throw new ApiError(detail || t('下载未完成'), undefined, response.status);
  }
  return response.blob();
}

/** Plain-text read (job console and friends); same token handling as studioFetch. */
export async function studioFetchText(path: string): Promise<string> {
  const response = await apiFetch(base + path, {headers: token ? {'X-Studio-Token': token} : {}});
  if (!response.ok) throw new ApiError(t('日志读取失败'), undefined, response.status);
  return response.text();
}
