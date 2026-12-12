# 补丁：Host/Origin 403 修复与访问策略（U135 / U147）

- 状态：**已落地（本地同源场景）；反代/远端场景未验证**
- 基线：`docs/patches/PATCH-ASSET-PLAN-2026-12-11.md`（HEAD `05ede99d5`，2026-12-11 10:45）
- 范围：基线之后未提交工作树
- 依赖：无；被 UI（本地文件选择）与所有 HTTP 面依赖

## 1. 动机

1. 旧 `src/web/api.py:99-107` 在中间件里内联判断 `Host`，只认 `127.0.0.1`/`localhost` 与 `--allow-host` 名单。浏览器经 `http://<lan-ip>:port` 访问时，页面能加载但后续请求被 403，用户看到的是"随机 403"（基线 U135）。
2. 同一段代码对 `Origin` 只做"存在即拒"的粗判，无法区分同源与跨源，导致合法的同源写请求也被挡（基线 U147）；同时缺少 CSRF 语义。
3. 需要一条可解释的策略：**信任本机环回 → 信任显式配置的来源 → 校验 Origin 与 Host 同端点 → 写请求要会话令牌**，且拒绝原因必须可诊断（不是笼统 403）。

设计/决策页：`docs/design/WEB-ACCESS-2026-12-11.md`（2026-12-11 补写，声明关闭 U135/U147；实现还覆盖 `src/web/profile.py` 与 `operon/headless.py`，本补丁只记录 `access.py`/`api.py` 的可核对行号）。

## 2. 涉及文件

| 文件 | 类型 | 要点 |
| --- | --- | --- |
| `src/web/access.py` | 新增 288 行 | 访问策略、来源解析、`admit()` 判定 |
| `src/web/api.py` | 修改 +62 | 中间件改为 `admit(...)`；X-Request-ID/安全头 |
| `operon/cli.py` | 修改 | `--allow-remote` 标志（help："Trust this machine's LAN addresses; server.allowed_origins is stricter"） |
| `tests/test_web_access.py` | 新增 196 行 | Host/Origin/CSRF 矩阵 |
| `tests/test_agent_scope_authorization.py` | 新增 67 行 | R39 作用域授权（伴随改动） |

## 3. 行为变化

### 3.1 策略对象

`src/web/access.py`：

- `OriginRule`（:45）表示 scheme/host/port；`parse_origin()`（:116）与 `parse_allowed_origins(values)`（:135）解析配置；
- `load_allowed_origins(directory, environ=None)`（:164）：从 `config.json` 的 `server.allowed_origins` 与环境变量 `OPERON_ALLOWED_ORIGINS` 合并；
- `local_addresses()`（:194）枚举本机地址（含 LAN IP）；
- `AccessPolicy.from_settings(settings)`（:224）构造策略；
- `admit(request, policy, *, token=None, enforce_csrf=...)`（:266）是唯一判定入口；返回 `Rejection(code, message)`（:68）或 `None`。

### 3.2 判定顺序与错误码

1. `Host` 不在信任集合 → `host_not_allowed`（:273）："This application service does not accept the requested host."
2. `Origin` 存在但其 host:port 与 `Host` 不同端点 → `origin_host_mismatch`（:283）："The Origin header does not match the Host header."
3. 写请求（非 `CSRF_EXEMPT_PREFIXES`，:36 = `("/api/agent/", "/api/v1/")`）缺少/过期会话令牌 → `session_token_required`（:287）："This session token is missing or stale; refresh the page."
4. 其余放行；`Origin` 从不回显到响应。

`_same_endpoint()`（:246）与 `_parse_origin_header()`（:254）负责端点比较；`split_host()`（:85）处理 `host:port` 与 IPv6 字面量。

### 3.3 中间件接线

`src/web/api.py`：`:29` 引入 access，`:40` 构造策略，`:106-124` 的 `local_boundary` 改为调用 `admit(request, policy, token=token, enforce_csrf=True)`；拒绝时返回 JSON 403（code/message），放行时补 `X-Request-ID` 与安全响应头。

### 3.4 与 U135/U147 的对应

| 基线条目 | 旧问题 | 本补丁 |
| --- | --- | --- |
| U135 | 内联 Host 判断 + `--allow-host`；LAN 访问 403 | 统一策略；`server.allowed_origins`/`OPERON_ALLOWED_ORIGINS` 显式放行；`--allow-remote` 信任本机 LAN 地址 |
| U147 | Origin 粗判，同源写被挡 | 同源 `Origin` 与 `Host` 端点一致即放行；跨源仍 403；写请求加会话令牌（CSRF） |

注意：基线 §9.2 的 U135/U147 仍标为 PARTIAL；按要求本任务**不修改基线文档**，故基线表不会自动回填，本补丁即为最新状态记录。

## 4. 协议与兼容性影响

- **同源浏览器行为不变**（`Host` 为环回）：`http://127.0.0.1:<port>`、`http://localhost:<port>` 直接可用，无需配置。
- **LAN/自定义域名**：必须把来源写进 `server.allowed_origins`（或 `OPERON_ALLOWED_ORIGINS`），或用 `--allow-remote` 信任本机全部 LAN 地址——后者是"方便但更宽"的开关，生产应使用显式来源。
- **反向代理**：未处理 `X-Forwarded-Host`/`X-Forwarded-Proto`；代理改写 `Host` 后会被判 `host_not_allowed`。当前部署必须让 `Host` 原样透传，或在配置里加入代理后的 host。
- **非浏览器客户端**（curl/CLI/MCP）：无 `Origin` 时不被同源校验拦截；写请求仍需会话令牌（`/api/v1/` 与 `/api/agent/` 豁免）。
- **无 CORS 响应头**：跨源浏览器调用依旧不可用（这是有意的，不是遗漏）。
- 403 响应体带 `code`，便于前端/日志区分三类拒绝；`X-Request-ID` 便于串联。

## 5. 测试证据

- `tests/test_web_access.py`（196 行）覆盖：环回放行、LAN 放行/拒绝、`Origin` 同源放行、跨源 403、`Origin` 与 `Host` 不一致、写请求缺令牌、豁免前缀、拒绝不回显 `Origin`。
- 与图/studio 测试同批运行：`36 passed in 6.80s`（`python3 -m pytest tests/test_graph_binding.py tests/test_web_access.py tests/test_studio_api.py -q`）。
- `tests/test_agent_scope_authorization.py`（67 行）为伴随新增（R39），本批未单独执行。
- 未做：真实浏览器 + LAN IP 的手工 E2E；反代（nginx/caddy）场景。

## 6. 未完成项与缺口

1. **反代头未支持**：`X-Forwarded-Host/Proto` 不识别，nginx 默认改 `Host` 会 403。
2. **`--allow-remote` 粒度粗**：信任本机全部 LAN 地址，无法只放行某个网段。
3. **无限流/审计**：403 只进普通日志，没有失败计数或封禁。
4. **令牌分发**：会话令牌仍由页面注入，没有 HttpOnly Cookie / SameSite 方案。
5. **IPv6 环回**（`[::1]`）与多网卡顺序未在测试中覆盖。
6. 基线 §9.2 的 U135/U147 未回填为 FIXED（本任务不改基线）。
7. 没有 `docs/` 下的访问策略运维页（配置键只在 `config.json` 示例与 CLI help 中出现）。

## 7. 复现命令

```bash
python3 -m pytest tests/test_web_access.py -q
python3 -m operon serve --help | grep -A2 allow-remote
# 手工：LAN IP 访问 → 配 server.allowed_origins 前后对比 403/200
```
