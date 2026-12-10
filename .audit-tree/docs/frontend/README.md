# Operon 前端与本地服务：完整技术说明

> 版本基线：Operon 5.11.4（安装树 `versions/5.11.4-c71240204b73`）。
> 本目录是“改之前先把现状写清楚”的产物：所有结论都对应到源码文件与行号；没有验证过的推断会显式标注“待确认”。

## 这套东西由哪些进程组成

```
┌──────────────────────────── Windows 桌面 ────────────────────────────┐
│ Operon Studio.exe（C# / WinForms，desktop/Program.cs）               │
│   ├─ 单实例 mutex + 激活事件                                         │
│   ├─ WebView2 承载前端（frontend/dist）                              │
│   └─ 子进程：python -I -X utf8 -B -u -m operon ... --wait-for-host   │
│         │  stdout: OPERON_READY {"url": ...}                         │
│         ▼                                                            │
│   FastAPI 应用（src/web/application.py + src/web/api.py）             │
│     ├─ JobService / RouteLibrary / 作业执行器（src/web/service.py）   │
│     ├─ 远端管理（src/web/remote_service.py，SSH + managed-v1）         │
│     ├─ 执行计划与准入（execution_plan.py / admission.py）             │
│     └─ 123 条 HTTP 路由（03-api.md）                                  │
└──────────────────────────────────────────────────────────────────────┘
          │ SSH（paramiko）                        │ 无桌面：operon serve / mcp
          ▼                                        ▼
┌──────────────────── 远端 Linux / Slurm ────────────────┐   ┌──────────────┐
│ operon.remote.server --serve（managed-v1）              │   │ CLI / MCP    │
│   ├─ code-<build>/ + env-<build>/                       │   │ 直接调同一   │
│   ├─ pool（multiprocessing + slots）                    │   │ 引擎         │
│   └─ srun -w <node> ... operon.worker                   │   └──────────────┘
└─────────────────────────────────────────────────────────┘
```

- **桌面 UI**：React 19 + Vite 7 + @xyflow/react 12 + Tailwind 4，`frontend/src` 共 13,643 行；`App.tsx` 一个 1,952 行的根组件。
- **本地服务**：`src/web` 共 10,212 行；`service.py` 2,214 行是事实上的核心；路由不是 APIRouter，而是 `mount_*(app, service)` 直接挂到 FastAPI `app` 上。
- **远端**：`operon/remote/*` 负责安装、传输、池与 srun 包装；`src/web/remote_service.py` 只是桌面侧的门面。
- **三条入口共用同一引擎**：桌面 HTTP、CLI（`operon ...`）、MCP（`operon mcp`）。三条入口的差异只在“谁持有进程、谁做鉴权、谁等结果”。

## 构建身份（build id）覆盖什么

`operon/build_identity.py` 现在把身份分成三层（见 `08-app-library-decoupling.md`）：

- **应用 build**：只对 `operon/`、`operon_sdk/`、`src/` 与根配置/启动脚本的 tar 取 sha256；
  `library/**` 不进入应用身份。
- **库 revision**：对已安装库的声明集合（包名、版本、每个算子的 `code_sha`/`declaration_sha`）取 sha256。
- **算子 digest**：单个算子的代码 + 声明 + 参数 schema + 文档 + 依赖的规范化哈希（目标形态，见 08）。

**`frontend/`、`docs/`、`desktop/` 不在应用 allowlist 里。** 因此：

- 改前端源码 → 只需 `npm run build` 产出 `frontend/dist`，**不会**改变应用 build / plugin_lock / 远端安装。
- 改 `library/seed/**` → 只改变库 revision 与相关算子的 digest；应用 build 不变，
  可以只同步库而不重装应用（app-only 安装 + `library/sync`）。
- 历史上“改一个算子要重装 6–8 分钟、CRLF 混入导致全库 hash mismatch”的根因是旧策略把整棵树
  算进每个算子的 `code_sha`；现在按 `scope = "implementation"` 逐实现取文件。

## 文档地图

| 文件 | 内容 |
| --- | --- |
| `01-host-and-process.md` | 桌面宿主、启动/退出协议、后端进程、端口与服务发现、重启语义 |
| `02-ui-shell.md` | 界面结构、页签/文档模型、算子库、画布、检查器、结果面板、对话框、快捷键 |
| `03-api.md` | 123 条 HTTP 端点全表（自动生成）+ 端点家族注解 |
| `04-state-machines.md` | 草稿、作业、远端连接、环境、算子库、路线版本的状态机与转换条件 |
| `05-data-models.md` | Graph v2、Workspace v1、Job/Artifact、契约、远端配置、目录布局 |
| `06-conflicts.md` | 已证实的“代码打架”清单：证据、影响、建议修法 |
| `07-stabilization-plan.md` | 稳定化原则、P0/P1/P2 修复顺序、验收标准 |
| `08-app-library-decoupling.md` | 应用/库/算子三层身份、app-only 安装、连接与运行门、库同步接口 |

## 术语

- **Graph**：画布上的工作流（schema_version 2），节点 + 边 + 内存/执行配置。
- **Workspace**：桌面保存的“所有页签 + 视口 + 面板宽度”（schema_version 1），存 `workspace.json`。
- **Route**：保存下来的工作流注册成的可复用子图；有 `id/version`，可被 `route` 节点引用。
- **Reader / Operator**：数据读取器 / 计算算子；前者只有输出端口，后者有输入输出与参数。
- **Port contract**：端口契约（logical type、dims、labels、info 规则）；连线前做兼容性检查。
- **plugin_lock**：保存工作流时冻结的算子包版本 + code_sha，执行时按它校验实现。
- **Environment（隔离环境）**：算子声明的 Python 依赖集合，按 `env-<hash>` 安装。
- **Pool**：多 workspace 共享的调度池；与“legacy launcher”互斥。
- **build id**：应用 + 内置库的源码身份；远端安装与握手以它为准。
