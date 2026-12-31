import {renderToStaticMarkup} from 'react-dom/server';
import {afterEach, expect, it, vi} from 'vitest';
import {StudioConsole} from './StudioConsole';
import {CORE_ENTRIES, P0_ENTRIES, P1_ENTRIES} from './studio/shared';
import {PlansPage} from './studio/PlansPage';
import {CapsulesPage} from './studio/CapsulesPage';
import {LibraryPage} from './studio/LibraryPage';
import {TreesPage} from './studio/TreesPage';
import {JobsPage} from './studio/JobsPage';
import {EnvironmentPage} from './studio/EnvironmentPage';
import {ExamplesPage} from './studio/ExamplesPage';
import {AssetsPage, OperatorsPage, PublishingPage} from './studio/MorePages';

const graph = {schema_version: 2 as const, name: '测试图', base_dir: '.', nodes: [], edges: [], memory: {enabled: true}};
const pages = [...CORE_ENTRIES, ...P0_ENTRIES, ...P1_ENTRIES];
const actions = [
  ['plans', '资产计划', '新建草稿'],
  ['assets', '资产库', '刷新'],
  ['capsules', '胶囊', '封装当前图'],
  ['graphs', '图', '在画布中编辑'],
  ['operators', '算子', '搜索算子 / 库'],
  ['libraries', '算子库', '导入 .whl'],
  ['connections', '连接', '刷新'],
  ['jobs', '运行 / 任务', '刷新'],
  ['results', '结果 / 产物', '刷新'],
  ['environments', '环境', '刷新'],
  ['receipts', '回执', '刷新'],
  ['templates', '参数集 / 模板', '刷新'],
  ['publishing', '发布 / 查看器', '刷新'],
  ['users', '用户 / 角色', '刷新'],
  ['examples', '示例图库', '搜索标题 / 标签'],
  ['storage', '存储 / 配额', '刷新'],
  ['notifications', '诊断 / 通知', '刷新'],
  ['indexes', '索引 / 清单', '刷新'],
  ['trees', '树', '旋转 90°'],
] as const;

afterEach(() => vi.unstubAllGlobals());

it('covers every console navigation entry with one page and a primary action', () => {
  const ids = pages.map(page => page.id);
  expect(new Set(ids).size).toBeGreaterThanOrEqual(19);
  expect(new Set(ids).size).toBe(ids.length);
  expect([...ids].sort()).toEqual(actions.map(([id]) => id).sort());
});

it.each(actions)('routes %s to its own heading and action', (id, title, action) => {
  vi.stubGlobal('window', Object.assign(new EventTarget(), {location: {hash: '#studio/' + id}}));
  const output = renderToStaticMarkup(<StudioConsole graph={graph} onClose={() => {}} onOpenGraph={() => {}}/>);
  const current = output.match(/class="sc-nav-item active"[^>]*><span>([^<]+)<\/span>/)?.[1];
  expect(current).toBe(pages.find(page => page.id === id)?.label);
  const main = output.match(/<main class="sc-main">([\s\S]*?)<\/main>/)?.[1] ?? '';
  expect(main).toContain('<h2>' + title + '</h2>');
  if (id === 'operators' || id === 'examples') {
    expect(main).toMatch(new RegExp('<input[^>]*placeholder="' + action + '"'));
  } else {
    const buttons = Array.from(main.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g));
    expect(buttons.map(match => match[1].replace(/<[^>]*>/g, '').trim())).toContain(action);
  }
});

it('core pages render their primary action without a data load', () => {
  expect(renderToStaticMarkup(<PlansPage/>)).toContain('新建');
  expect(renderToStaticMarkup(<CapsulesPage graph={graph}/>)).toContain('封装');
  expect(renderToStaticMarkup(<LibraryPage/>)).toContain('导入');
  expect(renderToStaticMarkup(<TreesPage/>)).toContain('树');
  expect(renderToStaticMarkup(<JobsPage/>)).toContain('运行');
  expect(renderToStaticMarkup(<EnvironmentPage/>)).toContain('环境');
  expect(renderToStaticMarkup(<ExamplesPage onOpenGraph={() => {}} onClose={() => {}}/>)).toContain('示例图');
  expect(renderToStaticMarkup(<AssetsPage/>)).toContain('资产库');
  expect(renderToStaticMarkup(<OperatorsPage/>)).toContain('算子');
  expect(renderToStaticMarkup(<PublishingPage/>)).toContain('发布');
  expect(renderToStaticMarkup(<PublishingPage/>)).toContain('算子库 · 算子');
});
