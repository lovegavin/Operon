import {isValidElement, type ReactNode} from 'react';
import {beforeEach, describe, expect, it, vi} from 'vitest';
import {LibraryCatalog} from './LibraryCatalog';
import {catalogue, type CatalogRow} from './updateClient';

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
vi.mock('./updateClient', () => ({catalogue: {list: vi.fn(), install: vi.fn()}}));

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
const onInstalled = vi.fn(async () => {});
function render() {hooks.cursor = 0; return LibraryCatalog({onInstalled});}
function mount() {const tree = render(); for (const effect of hooks.effects.splice(0)) void effect(); return tree;}
function button(label: string) {return elements(render()).find(e => e.type === 'button' && text(e.props.children as ReactNode).startsWith(label))!;}
function input() {return elements(render()).find(e => e.type === 'input')!;}

const row: CatalogRow = {name: 'operonsi-extended', display_name: 'Extended Chemistry', summary: '小分子与化学算子补充',
  library_version: '2.7.0', minimum_application: '5.11.4', operator_count: 12, reader_count: 3, environment_count: 2,
  tags: ['化学', '小分子'], categories: ['small-molecule'], compatible: true, installed: null};

beforeEach(() => {
  hooks.values = []; hooks.effects = []; hooks.cursor = 0; vi.clearAllMocks();
  vi.mocked(catalogue.list).mockResolvedValue({count: 1, total: 1, libraries: [row], source: 'cache', stale: true});
  vi.mocked(catalogue.install).mockResolvedValue({name: row.name, library_version: '2.7.0', message: '已安装算子库 Extended Chemistry（v2.7.0）。'});
});

describe('library catalogue', () => {
  it('lists the published libraries with their counts and cache provenance', async () => {
    mount();
    await vi.waitFor(() => expect(text(render())).toContain('Extended Chemistry'));
    expect(text(render())).toContain('12 个算子');
    expect(text(render())).toContain('当前展示缓存的目录，可能不是最新。');
    expect(catalogue.list).toHaveBeenCalledExactlyOnceWith('', {refresh: false, compatible: false});
  });
  it('searches and sends the typed term', async () => {
    mount();
    trigger(input(), 'onChange', {target: {value: 'docking'}});
    trigger(button('搜索'), 'onClick');
    await vi.waitFor(() => expect(catalogue.list).toHaveBeenCalledWith('docking', {refresh: true, compatible: false}));
  });
  it('installs a listed library and refreshes both sides', async () => {
    mount();
    await vi.waitFor(() => expect(text(render())).toContain('Extended Chemistry'));
    trigger(button('安装'), 'onClick');
    await vi.waitFor(() => expect(text(render())).toContain('已安装算子库 Extended Chemistry（v2.7.0）。'));
    expect(catalogue.install).toHaveBeenCalledExactlyOnceWith('operonsi-extended');
    expect(onInstalled).toHaveBeenCalledOnce();
    expect(catalogue.list).toHaveBeenLastCalledWith('', {refresh: false, compatible: false});
  });
  it('marks an installed library instead of offering the button again', async () => {
    vi.mocked(catalogue.list).mockResolvedValue({count: 1, total: 1, libraries: [{...row, installed: '2.7.0'}], source: 'live'});
    mount();
    await vi.waitFor(() => expect(text(render())).toContain('已安装'));
    expect(elements(render()).some(e => e.type === 'button' && text(e.props.children as ReactNode).startsWith('安装'))).toBe(false);
  });
  it('prints a failed catalogue read verbatim', async () => {
    vi.mocked(catalogue.list).mockRejectedValue(new Error('GitHub 暂时不可用，且没有缓存。'));
    mount();
    await vi.waitFor(() => expect(text(render())).toContain('GitHub 暂时不可用，且没有缓存。'));
    expect(elements(render()).some(e => e.props.role === 'alert')).toBe(true);
  });
});
