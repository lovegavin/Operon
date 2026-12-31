/**
 * UI session token.
 *
 * The local root authenticates every /api request with a short-lived bearer
 * token issued by /api/login (or injected by the desktop shell). The token is
 * deliberately kept in memory only: no cookie, localStorage or
 * sessionStorage. A page refresh asks the shell to inject it again, or the
 * user signs in again. WebSocket/SSE clients pass the same token.
 */

declare global {
  interface Window {
    /** Injected by the desktop shell (preload/init script) before the page loads. */
    __OPERONSI_UI_TOKEN__?: unknown;
  }
}

function injectedToken(): string {
  if (typeof window === "undefined") return "";
  const value = window.__OPERONSI_UI_TOKEN__;
  return typeof value === "string" ? value.trim() : "";
}

let token = injectedToken();

/** Current in-memory token ("" when signed out). */
export function sessionToken(): string {
  return token;
}

export function hasSessionToken(): boolean {
  return token !== "";
}

/** Studio UI reacts to this to reload the role after a login/logout. */
function broadcastSessionChange(): void {
  if (typeof window !== "undefined") window.dispatchEvent(new Event("operonsi:session-changed"));
}

export function setSessionToken(value: string): void {
  token = value.trim();
  broadcastSessionChange();
}

export function clearSessionToken(): void {
  token = "";
  broadcastSessionChange();
}

/** Authorization headers for fetch/XHR; empty when signed out. */
export function authHeaders(): Record<string, string> {
  return token ? {Authorization: `Bearer ${token}`} : {};
}
