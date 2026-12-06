# Operon 前端/服务端 HTTP API 参考（自动生成 + 人工注解）

本文件由仓库源码扫描生成：`src/web/**/*.py` 中所有 `@app/@router.(get|post|delete|put|patch)` 装饰器。
生成时间：2026-11-28。端点数与分组随代码变化需重新生成。

> 认证：除 `/health`、`/ready`、`/api/bootstrap` 外，所有请求需要 `X-Studio-Token`（桌面/headless 启动时随机生成，bootstrap 返回）。
> 错误体统一为 `{code, message, details?}`；`RemoteError` 映射 409/422，`GraphError/ValueError` 映射 422。

总计 **123** 条。按文件分组：

## `src/web/api.py`（41 条）

| 方法 | 路径 | 处理函数 | 行 |
| --- | --- | --- | --- |
| GET | `/health` | `health` | 140 |
| GET | `/ready` | `health` | 141 |
| GET | `/api/version` | `version` | 145 |
| GET | `/api/bootstrap` | `bootstrap` | 149 |
| GET | `/api/workspace` | `workspace` | 168 |
| POST | `/api/workspace` | `save_workspace` | 172 |
| GET | `/api/workflows` | `saved_workflows` | 177 |
| POST | `/api/workflows/prepare` | `prepare_workflow` | 181 |
| POST | `/api/workflows/export` | `export_workflow` | 185 |
| POST | `/api/workflows/export-yaml` | `export_public_yaml` | 190 |
| POST | `/api/workflows/import` | `import_workflow` | 197 |
| POST | `/api/routes/import-archive` | `import_route_archive` | 210 |
| POST | `/api/workflows/save` | `save_workflow` | 243 |
| GET | `/api/workflows/{key}` | `get_workflow` | 255 |
| GET | `/api/routes` | `routes` | 259 |
| POST | `/api/routes/register` | `register_routes` | 263 |
| GET | `/api/library/state` | `library_state` | 267 |
| POST | `/api/library/manage` | `manage_library` | 271 |
| GET | `/api/operators` | `operators` | 275 |
| POST | `/api/validate` | `validate` | 281 |
| POST | `/api/prepare-environment` | `prepare_environment` | 285 |
| POST | `/api/check-environment` | `check_environment` | 289 |
| POST | `/api/contracts` | `contracts` | 293 |
| POST | `/api/export` | `export` | 297 |
| POST | `/api/import` | `import_yaml` | 309 |
| POST | `/api/assets/batches` | `begin_upload` | 339 |
| POST | `/api/assets/batches/{key}/complete` | `complete_upload` | 345 |
| POST | `/api/assets/batches/{key}/cancel` | `cancel_upload` | 350 |
| POST | `/api/assets` | `upload` | 355 |
| GET | `/api/jobs` | `history` | 387 |
| POST | `/api/jobs` | `run_job` | 411 |
| GET | `/api/jobs/{key}` | `details` | 415 |
| POST | `/api/jobs/{key}/cancel` | `cancel` | 435 |
| GET | `/api/jobs/{key}/events` | `events` | 439 |
| GET | `/api/jobs/{key}/artifacts/{artifact_id}/preview` | `preview` | 493 |
| GET | `/api/jobs/{key}/artifacts/{artifact_id}/download` | `download` | 497 |
| GET | `/api/jobs/{key}/artifacts/{artifact_id}/files/{role}` | `artifact_file` | 503 |
| GET | `/api/jobs/{key}/exports/{index}` | `step_export` | 508 |
| GET | `/api/jobs/{key}/exports/{index}/download` | `export_download` | 515 |
| GET | `/api/jobs/{key}/exports/{index}/figure` | `figure` | 520 |
| GET | `/api/jobs/{key}/console` | `console` | 525 |

## `src/web/environment_api.py`（11 条）

| 方法 | 路径 | 处理函数 | 行 |
| --- | --- | --- | --- |
| GET | `/api/environments` | `list_environments` | 737 |
| POST | `/api/environments/{name}/dependencies/download` | `download_dependency` | 741 |
| POST | `/api/v1/environments/{name}/dependencies/download` | `download_dependency` | 742 |
| POST | `/api/environments/prepare` | `prepare` | 756 |
| POST | `/api/environments/{name}/retry` | `retry` | 785 |
| POST | `/api/v1/environments/{name}/retry` | `retry` | 786 |
| POST | `/api/environments/{name}/repair` | `repair_environment` | 794 |
| POST | `/api/environments/{name}/cancel` | `cancel` | 802 |
| POST | `/api/v1/environments/{name}/cancel` | `cancel` | 803 |
| GET | `/api/environments/{name}/log` | `read_log` | 862 |
| GET | `/api/v1/environments/{name}/log` | `read_log` | 863 |

## `src/web/execution_api.py`（3 条）

| 方法 | 路径 | 处理函数 | 行 |
| --- | --- | --- | --- |
| POST | `/api/execution/plan` | `plan` | 45 |
| GET | `/api/execution/resources` | `resources` | 49 |
| POST | `/api/assets/reference` | `upload_reference` | 53 |

## `src/web/library_api.py`（6 条）

| 方法 | 路径 | 处理函数 | 行 |
| --- | --- | --- | --- |
| GET | `/api/libraries` | `list_libraries_route` | 79 |
| POST | `/api/libraries/install` | `install_library_route` | 84 |
| DELETE | `/api/libraries/{name}` | `remove_library_route` | 109 |
| GET | `/api/route-collections` | `list_route_collections_route` | 122 |
| DELETE | `/api/route-collections/{slug}` | `remove_route_collection_route` | 127 |
| POST | `/api/routes/import-collection` | `import_collection_route` | 140 |

## `src/web/nodes_api.py`（4 条）

| 方法 | 路径 | 处理函数 | 行 |
| --- | --- | --- | --- |
| GET | `/api/nodes` | `nodes_inventory` | 8 |
| GET | `/api/v1/nodes` | `nodes_inventory` | 9 |
| GET | `/api/nodes/{key}` | `node_detail` | 13 |
| GET | `/api/v1/nodes/{key}` | `node_detail` | 14 |

## `src/web/plugin_api.py`（9 条）

| 方法 | 路径 | 处理函数 | 行 |
| --- | --- | --- | --- |
| POST | `/api/plugins/dependencies` | `dependencies` | 84 |
| GET | `/api/plugins` | `plugins` | 88 |
| POST | `/api/plugins/declarations` | `declarations` | 92 |
| GET | `/api/plugins/operations/{key}` | `operation` | 102 |
| POST | `/api/plugins/refresh` | `refresh` | 108 |
| POST | `/api/plugins/open-folder` | `open_folder` | 115 |
| POST | `/api/plugins/install` | `install` | 133 |
| POST | `/api/plugins/remove` | `remove` | 167 |
| POST | `/api/plugins/manage` | `manage` | 177 |

## `src/web/pool_api.py`（2 条）

| 方法 | 路径 | 处理函数 | 行 |
| --- | --- | --- | --- |
| GET | `/api/pool` | `pool_status` | 22 |
| POST | `/api/pool/stop` | `pool_stop` | 52 |

## `src/web/preferences.py`（2 条）

| 方法 | 路径 | 处理函数 | 行 |
| --- | --- | --- | --- |
| GET | `/api/preferences` | `read_preferences` | 37 |
| POST | `/api/preferences` | `write_preferences` | 41 |

## `src/web/remote_api.py`（33 条）

| 方法 | 路径 | 处理函数 | 行 |
| --- | --- | --- | --- |
| GET | `/api/remote` | `profiles` | 23 |
| GET | `/api/remote/summary` | `summary` | 27 |
| POST | `/api/remote/profiles` | `save` | 31 |
| POST | `/api/remote/{key}/connect` | `connect` | 35 |
| POST | `/api/remote/{key}/install` | `install` | 39 |
| POST | `/api/remote/{key}/refresh` | `refresh` | 47 |
| GET | `/api/remote/{key}/build` | `build` | 54 |
| GET | `/api/remote/{key}/setup` | `setup` | 58 |
| POST | `/api/remote/{key}/library/check` | `check_library` | 62 |
| POST | `/api/remote/{key}/library/install` | `install_library` | 66 |
| POST | `/api/remote/{key}/library/sync` | `sync_library` | 70 |
| GET | `/api/remote/{key}/library/plan` | `library_plan` | 74 |
| GET | `/api/remote/{key}/library/status` | `library_status` | 78 |
| GET | `/api/remote/{key}/environments` | `remote_environments` | 82 |
| POST | `/api/remote/{key}/environments/prepare` | `remote_prepare_environments` | 92 |
| POST | `/api/remote/{key}/environments/{name}/dependencies/download` | `remote_dependency_download` | 98 |
| POST | `/api/remote/{key}/environments/{name}/cancel` | `remote_cancel_environment` | 102 |
| POST | `/api/remote/{key}/environments/{name}/retry` | `remote_environment_retry` | 106 |
| POST | `/api/remote/{key}/environments/{name}/repair` | `remote_environment_repair` | 110 |
| GET | `/api/remote/{key}/environments/{name}/log` | `remote_environment_log` | 114 |
| GET | `/api/remote/{key}/resources` | `remote_resources` | 118 |
| POST | `/api/remote/{key}/resources/{name}/link` | `remote_resource_link` | 122 |
| POST | `/api/remote/{key}/resources/{name}/download` | `remote_resource_download` | 130 |
| DELETE | `/api/remote/{key}/resources/{name}/link` | `remote_resource_unlink` | 139 |
| POST | `/api/remote/{key}/resources/{name}/cancel` | `remote_resource_cancel` | 143 |
| GET | `/api/remote/{key}/resources/{name}/log` | `remote_resource_log` | 147 |
| GET | `/api/remote/{key}/pool` | `remote_pool` | 151 |
| POST | `/api/remote/{key}/pool/stop` | `remote_pool_stop` | 155 |
| POST | `/api/remote/{key}/trust` | `trust` | 159 |
| POST | `/api/remote/{key}/disconnect` | `disconnect` | 164 |
| POST | `/api/remote/{key}/remove` | `remove` | 169 |
| POST | `/api/remote/{key}/browse` | `browse` | 174 |
| POST | `/api/remote/{key}/source` | `source` | 178 |

## `src/web/resource_api.py`（8 条）

| 方法 | 路径 | 处理函数 | 行 |
| --- | --- | --- | --- |
| POST | `/api/browse` | `browse_directory` | 1575 |
| GET | `/api/resources` | `list_resources` | 1583 |
| POST | `/api/resources/{name}/download` | `download` | 1590 |
| POST | `/api/resources/{name}/link` | `link_resource` | 1601 |
| DELETE | `/api/resources/{name}/link` | `unlink_resource` | 1615 |
| POST | `/api/resources/{name}/cancel` | `cancel_download` | 1626 |
| GET | `/api/resources/operations/{job_id}` | `operation_status` | 1633 |
| GET | `/api/resources/{name}/log` | `log` | 1640 |

## `src/web/script_api.py`（4 条）

| 方法 | 路径 | 处理函数 | 行 |
| --- | --- | --- | --- |
| POST | `/api/scripts/inspect` | `inspect` | 64 |
| POST | `/api/scripts/extract` | `extract` | 82 |
| GET | `/api/operators/{identifier}/source` | `source` | 90 |
| POST | `/api/scripts/publish` | `publish` | 94 |

## 端点家族速览

- **会话/引导**：`/health`、`/ready`、`/api/version`、`/api/bootstrap`、`/api/preferences`。
- **工作区**：`/api/workspace`（GET 读、POST 写）。
- **校验**：`/api/validate`、`/api/contracts`、`/api/check-environment`、`/api/prepare-environment`。
- **工作流**：`/api/workflows`、`prepare`、`save`、`{key}`、`export`、`export-yaml`、`import`。
- **路线**：`/api/routes`、`register`、`import-archive`、`import-collection`、`/api/route-collections`。
- **作业**：`/api/jobs`（GET 列表 / POST 创建）、`{key}`、`cancel`、`events`(SSE)、`console`、`exports/*`、`artifacts/*`。
- **执行**：`/api/execution/plan`、`/api/execution/resources`、`/api/nodes`、`/api/v1/nodes`。
- **算子库/插件**：`/api/library/*`、`/api/libraries/*`、`/api/plugins/*`、`/api/operators`、`/api/scripts/*`。
- **远端**：`/api/remote/*`（profiles、connect、install、setup、refresh、trust、browse、source、library/*、environments/*、resources/*、pool）。
- **环境**：`/api/environments/*` 与 `/api/v1/environments/*` 别名。
- **大资源**：`/api/resources/*`（本地）与 `/api/remote/{key}/resources/*`（远端）。
- **存储/资产/查看器**：`/api/assets/*`、`/api/browse`、`/api/viewers*`、`/api/storage*`（部分在其它模块）。
