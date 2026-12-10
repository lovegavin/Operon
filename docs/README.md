# Operon documentation

Start with the page for the reader you are. Each role page is written for one
level of depth and links only what that reader needs; the reference list below
is the complete set of hand-written pages, grouped by task.

The installed build is the authority: `operon help`, `operon_guide` and
`operon capabilities` describe what you actually have. These pages describe
`main`.

## 接手 / Handover

新对话或新维护者先读 [HANDOVER/HANDOVER-2026-12-11.md](HANDOVER/HANDOVER-2026-12-11.md)：当前状态、清理规则、
文档配额与互链政策、验证命令。

## 6.0.0 设计集（当前权威）

| 文档 | 用途 | 状态 |
| --- | --- | --- |
| [DESIGN-2026-12-10.md](DESIGN-2026-12-10.md) | 6.0 设计与协议现状（唯一实现依据） | 定稿草案 |
| [DESIGN-DECISIONS-2026-12-10.md](DESIGN-DECISIONS-2026-12-10.md) | 22 条裁决（D28–D49）与 2.6 重签清单（十三处） | 定稿草案 |
| [OPERON_TECH_REPORT.md](OPERON_TECH_REPORT.md) | 自包含技术报告：设计、裁决、5 份协议 + 行为规范、测试规格、当前状态 | 对外版 |
| [design/TEST-SPEC-6.0.md](design/TEST-SPEC-6.0.md) | 测试规格：五层测试、必测用例、CF-1…22 表、门禁映射 | 执行中 |
| [audits/AUDIT-6.0-2026-12-11.md](audits/AUDIT-6.0-2026-12-11.md) | 六路审计证据与处置状态 | 已归档 |
| [design/protocols/PROTOCOL-STATUS.md](design/protocols/PROTOCOL-STATUS.md) | 冻结协议状态与重签流程 | 门禁 PASS 2.5（2026-12-11 重签） |

下表及以下各页是 5.x 参考；与上表冲突时以上表为准，6.0.0 发布时再统一。

## Choose your role

| You are | Start here | Depth |
| --- | --- | --- |
| An AI agent connected over MCP | [roles/agent.md](roles/agent.md) | Rules, first calls, a paste-ready prompt |
| An end user running analyses | [roles/user.md](roles/user.md) | Install, first analysis, results |
| A power user composing workflows | [roles/power-user.md](roles/power-user.md) | Authoring, freezing, hosts, export |
| A contributor to operators or the engine | [roles/contributor.md](roles/contributor.md) | Contracts, seed layout, validation |
| A maintainer cutting releases | [roles/maintainer.md](roles/maintainer.md) | Versioning, checklists, known debts |

## Reference

Install and run — [quickstart.md](quickstart.md),
[installation.md](installation.md), [windows_setup.md](windows_setup.md),
[desktop.md](desktop.md), [command_line_installation.md](command_line_installation.md),
[server_cli.md](server_cli.md).

Execution environments — [EXECUTION_ENVIRONMENTS.md](EXECUTION_ENVIRONMENTS.md),
[readiness.md](readiness.md), [dependency_isolation.md](dependency_isolation.md),
[stage_cache.md](stage_cache.md), [index_catalog.md](index_catalog.md), [resource_runtime.md](resource_runtime.md),
[large_resources.md](large_resources.md), [workflow_parameters.md](workflow_parameters.md).

Remote and servers — [REMOTE_EXECUTION.md](REMOTE_EXECUTION.md),
[SERVER_HANDSHAKE.md](SERVER_HANDSHAKE.md),
[SERVER_INSTALL_REPAIR.md](SERVER_INSTALL_REPAIR.md).

Data, results and export — [input_formats.md](input_formats.md),
[data_formats.md](data_formats.md), [data_contracts.md](data_contracts.md),
[result_viewers.md](result_viewers.md), [PUBLICATION_FIGURES.md](PUBLICATION_FIGURES.md),
[static_plotting.md](static_plotting.md),
[automatic_portable_export.md](automatic_portable_export.md),
[portable_packages_v3.md](portable_packages_v3.md).

Authoring workflows — [workflow_yaml_v3.md](workflow_yaml_v3.md),
[route_operators.md](route_operators.md), [workflow_parameters.md](workflow_parameters.md),
[script_operators_v3.md](script_operators_v3.md).

Authoring operators and Readers — [operator_protocol.md](operator_protocol.md),
[sdk_quickstart.md](sdk_quickstart.md), [sdk_reference.md](sdk_reference.md),
[operator_documentation.md](operator_documentation.md),
[reader_extensions.md](reader_extensions.md), [step_extensions.md](step_extensions.md),
[library_extensions.md](library_extensions.md), [package_protocol.md](package_protocol.md),
[plugins.md](plugins.md).

Automation and agents — [headless_api.md](headless_api.md),
[mcp_bootstrap.md](mcp_bootstrap.md),
[api_quickstart.md](api_quickstart.md), [agent_operations.md](agent_operations.md),
[agent_api.md](agent_api.md), [agent_environment_repair.md](agent_environment_repair.md),
[canvas_collaboration.md](canvas_collaboration.md).

Library and releases — [application_library_boundary.md](application_library_boundary.md),
[registry_maintenance.md](registry_maintenance.md),
[library_releases.md](library_releases.md),
[library_release_standard.md](library_release_standard.md),
[library_import_compatibility.md](library_import_compatibility.md),
[backend_versioning.md](backend_versioning.md), [localization.md](localization.md).

Product and release planning — [design/prd-5.12.73-full-toolkit.md](design/prd-5.12.73-full-toolkit.md),
[design/backlog-5.12.73.json](design/backlog-5.12.73.json).

Migration — [migration_v2.md](migration_v2.md),
[format_migration_v37.md](format_migration_v37.md).

Domain notes — [HIC.md](HIC.md), [microbiome.md](microbiome.md).

Candidate acceptance — [OPERON_3_TEST_ACCEPTANCE.md](OPERON_3_TEST_ACCEPTANCE.md),
[OPERON_3_TEST_INSTRUCTIONS_ZH.md](OPERON_3_TEST_INSTRUCTIONS_ZH.md) (packaging
inputs, not history).

## Directories

| Directory | What it is |
| --- | --- |
| [roles/](roles/) | The five reader-specific entry pages |
| [design/](design/README.md) | Architecture notes and design ledgers |
| [releases/](releases/README.md) | Release notes for the current line |
| [verification/](verification/README.md) | Surviving evidence and its standard |
| [operators/](operators/README.md) | Generated per-operator documentation |
| [audits/](audits/AUDIT-6.0-2026-12-11.md) | 6.0 六路审计证据（按轮次追加，只增不改） |
| [archive/](archive/README.md) | 冻结历史：被取代的技术报告与 5.x 证据 |

## Conventions

- Links are relative and never point into `library/seed/`.
- A page describes `main`; the installed build wins when they disagree.
- Counts are point-in-time. Re-run `operon registry check` for today's numbers.
- Historical notes are frozen. Older release notes live in the git history, not
  in this tree.
- 已被取代的整篇文档移入 `archive/` 并在其 README 登记；`coverage/` 只作为被引用的
  历史证据保留，不更新。
