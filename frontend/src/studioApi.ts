import {api, studioFetch, studioFetchBlob, studioFetchText} from './api';
import type {
  CapsuleDetail, CapsuleSummary, CatalogueOperator, ExampleGraph, LibraryBuildJob,
  LibraryStateView, PlanDetail, PlanDraftSummary, PublishedPlanSummary, StudioObject,
  TreeRecord,
} from './studioModel';
import type {Job} from './types';

const base = '/api/studio';

export type PlanList = {drafts: PlanDraftSummary[]; published: PublishedPlanSummary[]; plans?: unknown[]; count?: number; actor?: string | null};
export type ObjectList = {objects: StudioObject[]; counts?: Record<string, number>; actor?: string | null};
export type StudioObjects = {actor?: string | null; plans?: {drafts?: StudioObject[]; published?: StudioObject[]};
  capsules?: CapsuleSummary[]; libraries?: unknown[]; library_release?: unknown;
  trees?: (TreeRecord & {tree_fp?: string; name?: string; version?: string; owner?: string; path?: string})[];
  counts?: Record<string, number>};

export const studioApi = {
  plans: () => studioFetch<PlanList>(`${base}/plans`),
  plan: (id: string) => studioFetch<PlanDetail>(`${base}/plans/${encodeURIComponent(id)}`),
  createPlan: (title = '未命名资产计划') => studioFetch<PlanDetail>(`${base}/plans`, {method: 'POST', body: {title}}),
  savePlan: (id: string, plan: {title: string; entries: unknown[]}) =>
    studioFetch<PlanDetail>(`${base}/plans/${encodeURIComponent(id)}`, {method: 'PATCH', body: plan}),
  validatePlan: (id: string) => studioFetch<{draft_id: string; plan: PlanDetail['plan']; summary: PlanDraftSummary;
    readiness: PlanDetail['readiness']}>(`${base}/plans/${encodeURIComponent(id)}/validate`, {method: 'POST', body: {}}),
  publishPlan: (id: string) => studioFetch<{draft: PlanDetail['draft']; published: {path: string; plan_id: string;
    published_at: string; publisher: string}; plan: PlanDetail['plan']; summary: PublishedPlanSummary}>(
      `${base}/plans/${encodeURIComponent(id)}/publish`, {method: 'POST', body: {}}),
  published: (id: string) => studioFetch<{plan: PlanDetail['plan']; summary: PublishedPlanSummary;
    readiness: PlanDetail['readiness']}>(`${base}/published/${encodeURIComponent(id)}`),
  upload: (file: File) => studioFetch<{path: string; name: string; size: number; sha256: string}>(
    `${base}/uploads`, {method: 'POST', raw: file, headers: {'X-Filename': file.name}}),

  capsules: () => studioFetch<{capsules: CapsuleSummary[]}>(`${base}/capsules`),
  capsule: (id: string) => studioFetch<CapsuleDetail>(`${base}/capsules/${encodeURIComponent(id)}`),
  composeCapsule: (payload: {graph: unknown; parameters: Record<string, unknown>; asset_plan?: unknown}) =>
    studioFetch<{capsule_id: string; built?: boolean; path?: string}>(`${base}/capsules/compose`, {method: 'POST', body: payload}),
  buildCapsule: (source: string) => studioFetch<CapsuleDetail>(`${base}/capsules/build`, {method: 'POST', body: {source}}),
  importCapsule: async (file: File) => studioFetch<CapsuleDetail>(`${base}/capsules/import`, {method: 'POST', raw: file}),
  runCapsule: (id: string, execute = false) => studioFetch<{job?: string; status?: string; [key: string]: unknown}>(
    `${base}/capsules/${encodeURIComponent(id)}/run`, {method: 'POST', body: {execute}}),
  acceptCapsule: (id: string, note = '') => studioFetch<CapsuleDetail>(
    `${base}/capsules/${encodeURIComponent(id)}/accept`, {method: 'POST', body: {note}}),
  rejectCapsule: (id: string, reason: string) => studioFetch<CapsuleDetail>(
    `${base}/capsules/${encodeURIComponent(id)}/reject`, {method: 'POST', body: {reason}}),
  capsuleExport: (id: string) => studioFetchBlob(`${base}/capsules/${encodeURIComponent(id)}/export`),
  capsuleAssetPlan: (id: string) => studioFetch<{capsule_id: string; asset_plan: unknown; checks: unknown[]; bindings: unknown[]; manifest: Record<string, unknown>}>(`${base}/capsules/${encodeURIComponent(id)}/asset-plan`),

  libraryState: () => studioFetch<LibraryStateView>(`${base}/library`),
  libraryBuild: (source: string, name: string, version: string, output = '', operator = '') =>
    studioFetch<{job: LibraryBuildJob}>(`${base}/library/build`, {method: 'POST',
      body: {source, name, version, ...(output ? {output} : {}), ...(operator ? {operator} : {})}}),
  libraryJobs: () => studioFetch<{jobs: LibraryBuildJob[]}>(`${base}/library/jobs`),
  libraryJob: (id: string) => studioFetch<{job: LibraryBuildJob}>(`${base}/library/jobs/${encodeURIComponent(id)}`),
  cancelLibraryJob: (id: string) => studioFetch<{job: LibraryBuildJob}>(
    `${base}/library/jobs/${encodeURIComponent(id)}/cancel`, {method: 'POST', body: {}}),
  resumeLibraryJob: (id: string) => studioFetch<{job: LibraryBuildJob}>(
    `${base}/library/jobs/${encodeURIComponent(id)}/resume`, {method: 'POST', body: {}}),
  syncLibrary: () => studioFetch<{synced: number; packages?: unknown[]; remote?: boolean; message?: string}>(
    `${base}/library/sync`, {method: 'POST', body: {}}),

  examples: () => studioFetch<{examples: ExampleGraph[]}>(`/api/examples`),
  openExample: (id: string) => studioFetch<{graph: unknown; title?: string; id?: string}>(
    `/api/examples/${encodeURIComponent(id)}/open`, {method: 'POST', body: {}}),

  objects: () => studioFetch<StudioObjects>(`${base}/objects`),
  trees: async (): Promise<TreeRecord[]> => {
    const data = await studioFetch<StudioObjects>(`${base}/objects`);
    return (data.trees || []).map(item => ({...item, tree_fp: String(item.tree_fp || ''),
      title: item.title || item.name || item.tree_fp, members: item.members}));
  },
  treeFiles: (fingerprint: string, rel = '') => studioFetch<{path?: string;
    entries?: {name: string; path: string; kind: 'file' | 'dir' | 'directory'; size?: number}[]; truncated?: boolean}>(
      `${base}/trees/${encodeURIComponent(fingerprint)}/files?path=${encodeURIComponent(rel)}`),
  store: () => studioFetch<{root: string; entries: {key: string; path?: string; kind?: string; size?: number;
    last_used_at?: string; references?: unknown}[]; count: number}>(`${base}/store`),
  diagnostics: () => studioFetch<Record<string, unknown>>(`${base}/diagnostics`),
  identity: () => studioFetch<{actor?: string | null; authenticated?: boolean; role?: string;
    capabilities?: Record<string, boolean>}>(`${base}/identity`),
  treeFile: (fingerprint: string, path: string) => studioFetch<{path: string; text?: string; binary?: boolean;
    size?: number; truncated?: boolean}>(`${base}/trees/${encodeURIComponent(fingerprint)}/file?path=${encodeURIComponent(path)}`),

  catalog: () => api.catalog(),
  jobs: () => api.history(),
  job: (id: string) => api.job(id),
  cancelJob: (id: string) => api.cancel(id),
  jobConsole: (id: string) => studioFetchText(`/api/jobs/${encodeURIComponent(id)}/console`),
  operators: async (): Promise<CatalogueOperator[]> => {
    const catalog = await api.catalog();
    const rows: CatalogueOperator[] = [];
    const seen = new Set<string>();
    for (const library of (catalog as {libraries?: {name?: string; version?: string; operators?: {
      name: string; title?: string; description?: string; category?: string; parameters?: unknown;
      inputs?: string[]; outputs?: string[]}[]}[]}).libraries || []) {
      for (const operator of library.operators || []) {
        const key = `${library.name}/${operator.name}`;
        if (seen.has(key)) continue;
        seen.add(key);
        rows.push({name: operator.name, library: library.name, library_version: library.version,
          title: operator.title, description: operator.description, category: operator.category,
          parameters: operator.parameters, inputs: operator.inputs, outputs: operator.outputs});
      }
    }
    return rows;
  },
  environments: () => api.environments(),
  prepareEnvironments: (names?: string[]) => api.prepareEnvironments(names),
  retryEnvironment: (name: string) => api.retryEnvironment(name),
  cancelEnvironment: (name: string) => api.cancelEnvironment(name),
  environmentLog: (name: string) => api.environmentLog(name),
  viewers: (refresh = false) => api.viewers(refresh),
  installPlugin: (file: File) => api.installPlugin(file),
};

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export type {Job};
