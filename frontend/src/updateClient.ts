import {request} from './api';

/** One downloadable release asset; `sha256` is always present. */
export type ReleaseAsset = {
  name: string;
  url: string;
  sha256: string;
  size_bytes?: number;
};

/** A receipt from `operonsi.updates`; every state carries a human sentence. */
export type UpdateReceipt = {
  format?: string;
  state: string;
  message: string;
  installed_version?: string;
  installed_build?: string;
  current_version?: string;
  release_tag?: string;
  platform?: string;
  arch?: string;
  install_root?: string;
  asset?: ReleaseAsset;
  path?: string;
  sha256?: string;
  size_bytes?: number;
  checked_at?: string;
  updated_at?: string;
};

export type CatalogAsset = {
  platform: string;
  name: string;
  url: string;
  sha256: string;
  size_bytes: number;
};

export type CatalogRow = {
  name: string;
  display_name: string;
  summary: string;
  library_version: string;
  minimum_application: string;
  operator_count: number;
  reader_count: number;
  environment_count: number;
  tags: string[];
  categories: string[];
  compatible: boolean;
  installed?: string | null;
  reason?: string;
};

export type CatalogView = {
  count: number;
  total?: number;
  libraries: CatalogRow[];
  source?: string;
  stale?: boolean;
  release_tag?: string;
  message?: string;
};

export type CatalogInstallReceipt = {
  name: string;
  library_version: string;
  message?: string;
  [key: string]: unknown;
};

/**
 * Client for the update endpoints. No component reaches `fetch` directly, so a
 * single change here keeps the Windows, Linux and desktop builds aligned.
 */
export const updates = {
  check: (channel = 'stable', refresh = false) =>
    request<UpdateReceipt>(`/api/updates/check?channel=${encodeURIComponent(channel)}${refresh ? '&refresh=1' : ''}`),
  state: () => request<UpdateReceipt>('/api/updates/state'),
  download: () => request<UpdateReceipt>('/api/updates/download', {}),
  apply: (payload: {close_jobs?: boolean} = {}) => request<UpdateReceipt>('/api/updates/apply', payload),
};

/** Client for the GitHub operator-library catalogue. */
export const catalogue = {
  list: (query: string, options: {compatible?: boolean; refresh?: boolean; limit?: number} = {}) => {
    const params = new URLSearchParams();
    if (query.trim()) params.set('q', query.trim());
    if (options.compatible) params.set('compatible', '1');
    if (options.refresh) params.set('refresh', '1');
    params.set('limit', String(options.limit ?? 25));
    return request<CatalogView>(`/api/library/catalog?${params.toString()}`);
  },
  install: (name: string) => request<CatalogInstallReceipt>('/api/library/catalog/install', {name}),
};
