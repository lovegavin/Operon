import {renderToStaticMarkup} from 'react-dom/server';
import {expect, it} from 'vitest';
import manifest from '../../UI-ACTION-MANIFEST.json';
import {PlansPage} from './studio/PlansPage';
import {CapsulesPage} from './studio/CapsulesPage';
import {LibraryPage} from './studio/LibraryPage';
import {TreesPage} from './studio/TreesPage';
import {JobsPage} from './studio/JobsPage';
import {EnvironmentPage} from './studio/EnvironmentPage';
import {ExamplesPage} from './studio/ExamplesPage';
import {AssetsPage, OperatorsPage, PublishingPage} from './studio/MorePages';

const pages = manifest.pages as {id: string; actions: string[]; gaps?: string[]}[];
const objects = manifest.objects as {id: string; page: string; actions: string[]}[];
const graph = {schema_version: 2 as const, name: '测试图', base_dir: '.', nodes: [], edges: [], memory: {enabled: true}};

it('manifest keeps object pages and actions complete', () => {
  const ids = new Set(pages.map(page => page.id));
  expect(ids.size).toBeGreaterThanOrEqual(19);
  for (const object of objects) {
    expect(ids.has(object.page), object.id).toBe(true);
    expect(object.actions.length, object.id).toBeGreaterThan(0);
  }
  for (const page of pages) expect(page.actions.length, page.id).toBeGreaterThan(0);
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
