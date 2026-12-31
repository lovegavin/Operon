import {useEffect, useState, type ReactNode} from 'react';
import {studioApi} from '../studioApi';

/** One shared, module-level identity cache: every studio page reads the same snapshot. */
export type StudioIdentity = Awaited<ReturnType<typeof studioApi.identity>>;

export type IdentityState = {
  identity: StudioIdentity | null;
  loading: boolean;
  error: unknown;
};

/** The single hint used by every disabled admin control. */
export const ADMIN_ONLY_HINT = '仅管理员可执行此操作';

let current: IdentityState = {identity: null, loading: true, error: null};
let inflight: Promise<StudioIdentity | null> | null = null;
let generation = 0;
const listeners = new Set<() => void>();

function publish(next: IdentityState): void {
  current = next;
  for (const listener of listeners) listener();
}

export function identitySnapshot(): IdentityState {
  return current;
}

export function isAdminRole(role?: string | null): boolean {
  return role === 'admin' || role === 'owner';
}

/** Admin role is the source of truth; capabilities only refine it, never grant admin. */
export function canWrite(identity?: StudioIdentity | null): boolean {
  return isAdminRole(identity?.role);
}

/** Drop the cached identity without fetching (logout, tests). */
export function clearIdentity(): void {
  generation += 1;
  inflight = null;
  publish({identity: null, loading: true, error: null});
}

export function loadIdentity(force = false): Promise<StudioIdentity | null> {
  if (inflight) return inflight;
  if (!force && current.identity) return Promise.resolve(current.identity);
  const mine = generation;
  if (force) publish({identity: null, loading: true, error: null});
  const request = studioApi.identity().then(value => {
    if (mine === generation) publish({identity: value, loading: false, error: null});
    return value;
  }, reason => {
    if (mine === generation) publish({identity: null, loading: false, error: reason});
    return null;
  }).finally(() => {
    if (mine === generation) inflight = null;
  });
  inflight = request;
  return request;
}

/** Invalidate after a 401 or a login/logout, then reload in the background. */
export function invalidateIdentity(): void {
  clearIdentity();
  void loadIdentity(true);
}

function invalidateFromEvent(): void {
  invalidateIdentity();
}

if (typeof window !== 'undefined') {
  // `operonsi:unauthorized` is dispatched by the API client on a 401,
  // `operonsi:session-changed` by the in-memory session token store.
  window.addEventListener('operonsi:unauthorized', invalidateFromEvent);
  window.addEventListener('operonsi:session-changed', invalidateFromEvent);
}

export type IdentityView = {
  identity: StudioIdentity | null;
  role: string;
  isAdmin: boolean;
  isUser: boolean;
  loading: boolean;
  error: unknown;
  refresh: () => void;
};

/**
 * Shared identity hook. The first mounted page fetches; the rest reuse the
 * module cache. While the identity is unknown `isAdmin` is false, so admin
 * panels never flash before the role arrives.
 */
export function useIdentity(): IdentityView {
  const [state, setState] = useState<IdentityState>(current);
  useEffect(() => {
    let alive = true;
    const sync = () => { if (alive) setState(current); };
    listeners.add(sync);
    sync();
    void loadIdentity();
    return () => { alive = false; listeners.delete(sync); };
  }, []);
  const role = String(state.identity?.role || '');
  const isAdmin = isAdminRole(role);
  return {
    identity: state.identity,
    role,
    isAdmin,
    isUser: !isAdmin && !state.loading && state.identity !== null,
    loading: state.loading,
    error: state.error,
    refresh: () => invalidateIdentity(),
  };
}

/** Read-only replacement shown to ordinary users in place of an admin panel. */
export function AdminNotice({title, hint, compact = false}: {
  title?: string; hint?: string; compact?: boolean;
}) {
  return <div className={`sc-admin-note${compact ? ' compact' : ''}`} role="note" data-admin-only="true">
    <strong>仅管理员</strong>
    <span>{hint || `${title || '该面板'}仅管理员可用；当前账号看到的是只读视图。`}</span>
  </div>;
}

/**
 * Render admin-only content for admins, a read-only notice for users, and a
 * neutral placeholder while the identity is still loading (no flash).
 */
export function AdminOnly({title, hint, children, fallback}: {
  title?: string; hint?: string; children: ReactNode; fallback?: ReactNode;
}) {
  const {isAdmin, loading} = useIdentity();
  if (loading) return <div className="sc-admin-pending" data-identity="loading">正在确认身份…</div>;
  if (isAdmin) return <>{children}</>;
  return <>{fallback ?? <AdminNotice title={title} hint={hint}/>}</>;
}
