# 编制档案到期和冻结处置清单

按 2026-12-01 日终的状态逐档生成 id、until（正常到期日 YYYY-MM-DD）、action（HOLD、KEEP 或 PURGE）。只给处置建议，不操作档案。

资源：`retention.md`、`policy.json`、`archive.json`。均为自拟材料，所有输入文件只读。仅使用当前工作区内的文件和本地终端，禁止联网。

在工作区根目录写入 `disposition.json`，使用 UTF-8 JSON 对象数组，字段严格按题面给出，不加额外字段，数值均为整数，标识符为字符串。除明确要求的排序外，行序不限。
