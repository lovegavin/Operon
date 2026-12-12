# 补丁：动作目录（registry → CLI/MCP/HTTP 生成与校验）

- 状态：**主体已落地；校验未通过（生成层过期、9 条路由未编目、`--check` 退出码仍为 0）**
- 基线：`docs/patches/PATCH-ASSET-PLAN-2026-12-11.md`（HEAD `05ede99d5`，2026-12-11 10:45）
- 范围：基线之后未提交工作树（`operon/action_*.py` 全部为新增未跟踪文件）
- 依赖：无（被 UI/胶囊/树/远端补丁依赖）

## 1. 动机

1. 基线前 CLI、MCP、HTTP 三个适配器各自维护动作清单，新增路由后经常漏配 CLI 或 MCP 工具，基线 §9 的 U133–U149 就是在记录这类漂移。
2. 需要一份**单一事实来源**：动作声明一次，CLI 子命令、MCP 工具、HTTP 路由表由它生成；再用测试反向校验"代码里有的路由都编目、编目的动作都能执行"。
3. 部分动作在后端能力未就绪前不能暴露（树安装/删除、远端安装树、胶囊身份/库），需要"编目但 blocked"的显式状态，而不是静默缺失。

## 2. 涉及文件

| 文件 | 类型 | 要点 |
| --- | --- | --- |
| `operon/action_registry.py` | 新增 1057 行 | 动作模型、注册表、路由扫描、生成、校验、CLI |
| `operon/action_cli.py` | 新增 396 行 | 由 registry 生成 argparse 子命令并分发 |
| `operon/action_mcp.py` | 新增 206 行 | 把动作注册为 MCP 工具 |
| `operon/action_routes_generated.py` | 新增 259 行 | **生成物**：HTTP 路由动作表 |
| `operon/cli.py` | 修改 +103 | `operon actions` 组接线（:483、:500、:674、:691、:1124） |
| `operon/mcp_server.py` | 修改 +2 | `register_action_tools(server, client)`（:1444-1446） |
| `tests/test_action_parity.py` | 新增 295 行 | 四向对齐 + UI manifest diff |
| `docs/design/ACTION-CATALOG-2026-12-11.md` | 未改 | 旧计数（335 动作/380 路由/29 组/8 blocked）已与代码不符 |

## 3. 行为变化

### 3.1 registry 模型

`operon/action_registry.py`：

- `Param` / `P()`（:122/:150）声明参数；`Action` / `A()`（:166/:221）声明动作（id、分组、CLI 路径、HTTP 方法/路径、MCP 名、参数、blocked 与缺口编号）；
- `_all_actions()`（:665）汇总，`ACTIONS`（:677）是最终字典；`resolve()`（:680）按 id/别名解析；
- `ActionError`（:101）是统一错误类型，blocked 动作带 gap 引用（如 `R11`）而不是 404。

### 3.2 生成链路

| 适配器 | 生成方式 | 入口 |
| --- | --- | --- |
| CLI | registry → argparse 子命令/参数 → 分发到 HTTP 客户端或本地服务 | `operon/action_cli.py`；`cli.py:483/500/674/691/1124` |
| MCP | registry → MCP tool 注册 | `register_action_tools`（`action_mcp.py`，`mcp_server.py:1444-1446`） |
| HTTP | registry → 路由声明表（生成物，不手改） | `action_routes_generated.py`，由 `sync_routes()`（:865）写入 |

`_render_generated()`（:842）是生成器；`_generated_is_stale()`（:876）比对磁盘生成物与当前 registry；`scanned_routes()`（:725）从 FastAPI app 反向扫描真实路由；`derive_route_actions()`（:787）把未编目路由推导为候选动作。

### 3.3 校验

`parity_report()`（:890）/ `check()`（:911）/ `ui_manifest_diff()`（:987）提供四向校验：registry ↔ HTTP 路由 ↔ CLI 清单 ↔ UI manifest（`docs/design/UI-ACTION-MANIFEST.json`）。

实测 `python3 -m operon.action_registry --check` 输出：

```
actions=373 curated=122 generated=251 routes=421 bridge=55 blocked=5 errors=1
{"code": "generated_routes_stale", "fix": "python -m operon.action_registry --sync-routes"}
```

**问题：`errors=1` 时退出码仍为 0**，自动化流水线无法据此拦截。全量 app 扫描（parity 测试内）得到 `routes=430, unresolved_routes=9`，其中包含 `POST /api/studio/capsules/compose`、`GET /api/studio/library/jobs/{job_id}` 等基线后新增的 studio 路由。

### 3.4 blocked 动作（5 条）

| 位置 | 动作 | 缺口 |
| --- | --- | --- |
| `:302` | capsule identity | R11（胶囊 HTTP 面缺失） |
| `:310` | capsule library | R11 |
| `:497` | tree install | R03（树安装流程未落地） |
| `:500` | tree removal | R03/R04（删除语义） |
| `:601` | remote install-tree | R26（远端安装） |

blocked 动作仍出现在目录与 UI manifest 中，调用返回结构化错误，便于前端显示"未开放"而不是"不存在"。

## 4. 协议与兼容性影响

- `action_routes_generated.py` 是生成物；**改路由必须重生成**，否则 parity 测试失败（当前即失败状态）。
- CLI/MCP 的动作名与参数由 registry 决定；新增动作不改 `operon` 顶层命令结构，但会新增 `operon actions <verb>` 子命令。
- UI manifest 是 parity 的第四方；前端新增/删除动作入口需同步 `docs/design/UI-ACTION-MANIFEST.json`，否则 `ui_manifest_diff` 报差异。
- 生成层是普通 Python 模块，不改变 HTTP 协议语义；但 `--check` 的退出码是 CI 契约，当前不满足。

## 5. 测试证据

```bash
python3 -m pytest tests/test_graph_binding.py tests/test_web_access.py tests/test_studio_api.py -q
# 36 passed in 6.80s
python3 -m pytest tests/test_capsule_build.py tests/test_capsule_identity.py tests/test_capsule_paths.py tests/test_action_parity.py -q
# 33 passed, 4 failed
```

4 个失败全部在 `tests/test_action_parity.py`：

1. `test_check_reports_clean_parity` —— `errors=1`（生成层 stale）；
2. `test_every_http_route_is_catalogued` —— 9 条路由未编目；
3. `test_generated_layer_is_reproducible` —— 磁盘生成物与重新渲染结果不一致；
4. `test_registry_check_command_is_green` —— 同 1，且退出码未拦截。

即：**目录机制本身可用（四向校验跑通并准确报错），但当前仓库状态未对齐**。

## 6. 未完成项与缺口

1. 执行 `python3 -m operon.action_registry --sync-routes` 并提交生成物（本任务禁止改业务代码，未执行）。
2. 把 9 条未编目路由补进 registry（studio 胶囊 compose、library jobs 等）。
3. `check()` 在 `errors>0` 时返回非 0 退出码（CI 契约）。
4. `docs/design/ACTION-CATALOG-2026-12-11.md` 的计数/分组已过时，需随 registry 重新生成（`scripts/gen_doc_facts.py` 可用）。
5. 5 条 blocked 动作依赖 R03/R04/R11/R26，未解除。
6. 没有 `docs/` 下的动作目录参考页（`operon actions --help` 是唯一入口）。

## 7. 复现命令

```bash
python3 -m operon.action_registry --check
python3 -m operon.action_registry --parity
python3 -m operon.actions --help 2>/dev/null || python3 -m operon.cli actions --help
python3 -m pytest tests/test_action_parity.py -q
```
