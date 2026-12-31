import {isValidElement, type ReactNode} from 'react';
import {beforeEach, describe, expect, it, vi} from 'vitest';
import {UpdatesSection} from './UpdatesSection';
import {updates, type UpdateReceipt} from './updateClient';

const hooks = vi.hoisted(() => ({values: [] as unknown[], cursor: 0, effects: [] as (() => unknown)[]}));
vi.mock('react', async original => ({...await original<typeof import('react')>(),
  useEffect: (fn: () => unknown) => {hooks.effects.push(fn);},
  useRef: () => ({current: undefined}),
  useState: (initial: unknown) => {
    const index = hooks.cursor++;
    if (!(index in hooks.values)) hooks.values[index] = initial;
    return [hooks.values[index], (next: unknown) => {hooks.values[index] = typeof next === 'function' ? next(hooks.values[index]) : next;}];
  },
}));
vi.mock('./updateClient', () => ({updates: {check: vi.fn(), state: vi.fn(), download: vi.fn(), apply: vi.fn()}}));

type Element = {type: unknown; props: Record<string, unknown>};
function elements(node: ReactNode): Element[] {
  if (Array.isArray(node)) return node.flatMap(elements);
  if (!isValidElement<Record<string, unknown>>(node)) return [];
  return [node, ...elements(node.props.children as ReactNode)];
}
function text(node: ReactNode): string {
  if (Array.isArray(node)) return node.map(text).join('');
  if (isValidElement<Record<string, unknown>>(node)) return text(node.props.children as ReactNode);
  return typeof node === 'string' || typeof node === 'number' ? String(node) : '';
}
function trigger(element: Element, event: string, value: unknown = {}) {(element.props[event] as (value: unknown) => void)(value);}
function render() {hooks.cursor = 0; return UpdatesSection();}
function mount() {const tree = render(); for (const effect of hooks.effects.splice(0)) void effect(); return tree;}
function button(label: string) {return elements(render()).find(e => e.type === 'button' && text(e.props.children as ReactNode).startsWith(label))!;}

const idle: UpdateReceipt = {state: 'idle', message: '尚未检查更新。', installed_version: '5.12.25', platform: 'windows', arch: 'x64'};
const available: UpdateReceipt = {state: 'update_available', message: '发现新版本 5.12.26。', installed_version: '5.12.25',
  current_version: '5.12.26', platform: 'windows', arch: 'x64', asset: {name: 'OperonSI_Setup_5.12.26_windows_x64.exe', url: 'u', sha256: 'a'.repeat(64)}};

beforeEach(() => {
  hooks.values = []; hooks.effects = []; hooks.cursor = 0; vi.clearAllMocks();
  vi.mocked(updates.state).mockResolvedValue(idle);
  vi.mocked(updates.check).mockResolvedValue({...idle, state: 'up_to_date', message: '已是最新版本 5.12.25。'});
  vi.mocked(updates.download).mockResolvedValue({...available, state: 'ready', message: '更新已下载，可以安装。'});
  vi.mocked(updates.apply).mockResolvedValue({...available, state: 'applied', message: '安装程序已启动，桌面完成后自动重启。'});
});

describe('update section', () => {
  it('reads the installed version once and reports it verbatim', async () => {
    mount();
    await vi.waitFor(() => expect(text(render())).toContain('v5.12.25'));
    expect(updates.state).toHaveBeenCalledOnce();
    expect(text(render())).toContain('尚未检查更新。');
    expect(button('下载更新').props.disabled).toBe(true);
    expect(button('安装并重启').props.disabled).toBe(true);
  });
  it('checks GitHub and prints the new version', async () => {
    vi.mocked(updates.check).mockResolvedValue(available);
    mount();
    trigger(button('检查更新'), 'onClick');
    await vi.waitFor(() => expect(text(render())).toContain('发现新版本 5.12.26。'));
    expect(updates.check).toHaveBeenCalledExactlyOnceWith('stable', true);
    expect(text(render())).toContain('v5.12.26');
  });
  it('offers download only after an update was found and shows the receipt', async () => {
    vi.mocked(updates.state).mockResolvedValue(available);
    mount();
    trigger(button('下载更新'), 'onClick');
    await vi.waitFor(() => expect(text(render())).toContain('更新已下载，可以安装。'));
    expect(updates.download).toHaveBeenCalledOnce();
    expect(button('安装并重启').props.disabled).toBe(false);
  });
  it('prints the server error verbatim instead of a placeholder', async () => {
    vi.mocked(updates.check).mockRejectedValue(new Error('GitHub 返回 403（请求过于频繁）。'));
    mount();
    trigger(button('检查更新'), 'onClick');
    await vi.waitFor(() => expect(text(render())).toContain('GitHub 返回 403（请求过于频繁）。'));
    expect(elements(render()).some(e => e.props.role === 'alert')).toBe(true);
  });
});
