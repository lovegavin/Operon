# Operon 协议与操作教程（protocol/）

**适合谁读**：第一次用 Operon 做事的人——不论是自己在桌面上搭图，还是让 AI agent 通过 CLI / MCP 替你搭图、跑作业、收结果。

**读完能做什么**：知道该读哪一份、先读哪一份；能分清「界面操作」「命令行」「MCP 工具」「工作区目录」四件事各自的入口；遇到报错时知道去哪一份里找对应章节。

## 这套文档是什么

这里放的是**面向使用者的操作教程**，不是设计文档，也不是 API 参考。内容按「你手上有什么入口」拆成四份，互相引用但不重复：

| 文件 | 给谁看 | 读完能做什么 | 什么时候读 |
| --- | --- | --- | --- |
| [`ui.md`](ui.md) | 用桌面窗口的人 | 认全顶栏、算子库、画布、检查器、结果面板、运行状态、服务器面板、设置里的每个按钮，知道一条路线从拖节点到看结果的完整路径 | 第一次打开 Operon Studio，或想确认某个面板在哪 |
| [`cli.md`](cli.md) | 用终端 / 写脚本的人 | 用 `operon` 的 33 个子命令查算子、验图、提交作业、取产物、装库、管服务器 | 想复现、批量、或把 Operon 接进自己的脚本 |
| [`mcp.md`](mcp.md) | 把 Operon 交给 AI agent 的人 | 选对接入方式、写对客户端配置、看懂 147 个 `operon_*` 工具的分类、走完一次「搜索→描述→建图→校验→提交→取产物」 | 让 Claude / Cursor / Codex / VS Code / DSH 之类的客户端操作 Operon |
| [`workspace.md`](workspace.md) | 需要管文件和交付物的人 | 知道默认工作区在哪、任务目录怎么摆、结果怎么被发现、怎么归档、大文件怎么进 | 建新任务、交接、清理磁盘、排查「东西去哪了」 |

**先读哪个**：

1. 只想「打开软件点一点」→ 先读 [`ui.md`](ui.md) 的前三节，够用了。
2. 想让 agent 干活 → 先读 [`mcp.md`](mcp.md) 的「三种接入方式」和「一次完整示例」，再读 [`workspace.md`](workspace.md) 的任务目录规范。
3. 只想知道文件落在哪 → 直接 [`workspace.md`](workspace.md)。
4. 想把流程写进脚本或 CI → [`cli.md`](cli.md) + [`workspace.md`](workspace.md) 的「产物如何被发现」。

## 与仓库其它文档的关系

- `docs/` 是**开发者与设计文档**（宿主进程、前端状态机、API、数据模型）。要改代码去那里，不要拿它当用户手册。
- `prompt/START.md` 是**可以直接粘给 agent 的提示词**；`prompt/main-prompt.md` 是更完整的任务派工主提示词。
- `operon/guides/*.md` 是**服务端内置引导**（`start`、`operators`、`canvas`、`workflow`、`jobs`、`results`、`api`、`bootstrap`），MCP 与 CLI 都从同一份文本取内容。本目录的教程会指向它们，但不会复制它们。
- `protocol/` 不替代 `--help`：参数以 `operon <cmd> --help` 为准，本文只解释怎么用。

## 事实口径

- 本目录按 **Operon 5.12.11**（`operon --version`）核对；命令行参数来自 `operon --help` 与各子命令 `--help` 的实测输出，界面文案来自 `frontend/src/` 源码与 `docs/desktop.md`。
- 界面会随版本变化。凡是无法从源码确认的细节，正文都写成「以当前版本界面为准」，不编造按钮。
- 命令输出统一是 JSON（stdout），诊断信息走 stderr；MCP 工具返回结构化对象。示例里的输出做过截断，只保留关键字段。

## 约定

- 路径一律写正斜杠（`D:/Operon Studio/Operon/workspace`），Windows 上也一样，避免 JSON 转义问题。
- 「注意」块写的是会让人卡住的坑，不是可选项。
- 术语保留英文：graph、node、operator、Reader、job、run、artifact、profile、spine。
