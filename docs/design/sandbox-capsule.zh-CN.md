# 沙箱胶囊与执行协议（中文导读，非规范性）

> 本文件是**非规范性导读**，不是英文规范的翻译、派生或替代版本。规范性定义唯一见
> [`docs/design/sandbox-capsule.md`](sandbox-capsule.md)（revision 2.5, `frozen as M0`）。
> 与英文版冲突时以英文版为准；实现、测试、审计与交接都只引用英文版。

## 阅读顺序

1. 英文版 §0（定位与术语）→ §7（不变量）→ §19（里程碑与门）。
2. 五份冻结协议：`docs/design/protocols/`（CAPSULE-MANIFEST-v1、RECEIPT-STATE-v1、
   SLOT-ABI-v1、REMOTE-CAPSULE-v1、ASSET-MANIFEST-v1）。
3. 中文材料：`docs/coverage/HANDOVER-2026-12-10.md`（交接与下一步）、
   `docs/coverage/PRODUCT-TECH-REPORT-2026-12-10.md`（产品技术报告）。

## 为什么只有导读

此前的中文镜像逐段手工同步，产生了与英文规范不一致的规范性句子（审计 doc-r6 P0-2）。
为消除"第二份事实"，中文文件不再承载任何规范性内容；需要中文的读者请以上述中文材料
配合英文规范阅读。

---

## 附录：owner 2026-12-10 架构规则（与英文设计 §14 一致）

- 升级只新增树并切换 `current`；被替换的树标记 `retired` 并**永不删除**，可随时切回；只有 `tree forget --delete <tree_fp>` 显式删除。
- 一台物理机同一时刻只允许一个 Operon 实例运行（租约）；可存在多棵应用树，位置任意、不要求同父目录；`versions/` 只是一棵树内部的实现细节。
- 远端不受单实例限制；本地启动的应用与远端对端一一对应（1:1），不得一对多。
