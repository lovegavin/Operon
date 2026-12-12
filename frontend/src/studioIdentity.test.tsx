/**
 * Role gating for the Studio UI.
 *
 * These are element-tree assertions on server-rendered markup: an admin panel
 * must be absent for an ordinary user (who sees a read-only notice instead) and
 * absent while the identity is still loading, and switching the signed-in role
 * must hide/show the panel immediately through the shared identity cache.
 */
import {renderToStaticMarkup} from 'react-dom/server';
import type {ReactElement} from 'react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';

vi.mock('./studioApi', () => ({studioApi: {identity: vi.fn()}}));

import {studioApi} from './studioApi';
import {clearIdentity, loadIdentity} from './studio/access';
import {LibraryPage} from './studio/LibraryPage';
import {PlansPage} from './studio/PlansPage';
import {PublishingPage, UsersPage} from './studio/MorePages';

type Identity = Awaited<ReturnType<typeof studioApi.identity>>;

function makeIdentity(role: 'admin' | 'user'): Identity {
  return {
    actor: role === 'admin' ? 'root' : 'guest',
    authenticated: true,
    role,
    capabilities: {write: role === 'admin'},
  } as Identity;
}

async function signInAs(role: 'admin' | 'user'): Promise<void> {
  clearIdentity();
  vi.mocked(studioApi.identity).mockResolvedValueOnce(makeIdentity(role));
  await loadIdentity();
}

const render = (element: ReactElement): string => renderToStaticMarkup(element);

beforeEach(() => {
  vi.mocked(studioApi.identity).mockReset();
  clearIdentity();
});

afterEach(() => {
  vi.mocked(studioApi.identity).mockReset();
  clearIdentity();
});

describe('before the identity arrives', () => {
  it('shows a neutral placeholder instead of flashing an admin panel', () => {
    const publish = render(<PublishingPage/>);
    expect(publish).toContain('正在确认身份…');
    expect(publish).not.toContain('检查并发布</button>');
    expect(publish).not.toContain('data-admin-only');

    const library = render(<LibraryPage/>);
    expect(library).not.toContain('开始打包</button>');
    expect(library).not.toContain('data-admin-only');
  });
});

describe('admin', () => {
  it('sees the install/build, publish and account panels', async () => {
    await signInAs('admin');

    const library = render(<LibraryPage/>);
    expect(library).toContain('本地包目录');
    expect(library).toContain('开始打包</button>');
    expect(library).toContain('导入 .whl');
    expect(library).not.toContain('data-admin-only');
    expect(library).not.toContain('正在确认身份…');

    const publish = render(<PublishingPage/>);
    expect(publish).toContain('检查并发布</button>');
    expect(publish).not.toContain('data-admin-only');

    const users = render(<UsersPage/>);
    expect(users).toContain('管理员身份');
  });
});

describe('ordinary user', () => {
  it('does not see the panels and gets a read-only notice instead', async () => {
    await signInAs('user');

    const library = render(<LibraryPage/>);
    expect(library).not.toContain('开始打包</button>');
    expect(library).toContain('仅管理员');
    expect(library).toContain('远端库同步仅管理员可用');
    // The header action stays in place for layout, disabled with an explanation.
    expect(library).toContain('title="仅管理员可导入和安装算子库"');
    expect(library).toContain('disabled=""');

    const publish = render(<PublishingPage/>);
    expect(publish).not.toContain('检查并发布</button>');
    expect(publish).toContain('仅管理员');

    const users = render(<UsersPage/>);
    expect(users).toContain('仅管理员');
    expect(users).toContain('创建、禁用、删除账号');

    const plans = render(<PlansPage/>);
    expect(plans).toContain('仅管理员');
    expect(plans).toContain('仅管理员可执行此操作');
  });
});

describe('role switch', () => {
  it('removes the admin panel as soon as the user role is published', async () => {
    await signInAs('admin');
    expect(render(<PublishingPage/>)).toContain('检查并发布</button>');

    await signInAs('user');
    const user = render(<PublishingPage/>);
    expect(user).not.toContain('检查并发布</button>');
    expect(user).toContain('仅管理员');

    await signInAs('admin');
    expect(render(<PublishingPage/>)).toContain('检查并发布</button>');
  });
});
