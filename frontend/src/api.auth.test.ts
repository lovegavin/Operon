import {afterEach, describe, expect, it, vi} from 'vitest';

afterEach(() => vi.unstubAllGlobals());

const reply = (status: number, value: unknown) => ({ok: status < 400, status, json: async () => value});

describe('UI bearer token', () => {
  it('uses the token injected by the desktop shell for HTTP and EventSource URLs', async () => {
    vi.stubGlobal('window', Object.assign(new EventTarget(), {__OPERONSI_UI_TOKEN__: 'shell-token'}));
    const fetchMock = vi.fn().mockResolvedValue(reply(200, {token: 'studio-token'}));
    vi.stubGlobal('fetch', fetchMock);
    const {api} = await import('./api');

    await api.bootstrap();

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/bootstrap');
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer shell-token');
    expect(api.url('/api/jobs/abc/events')).toBe('/api/jobs/abc/events?token=shell-token');
  });
});
