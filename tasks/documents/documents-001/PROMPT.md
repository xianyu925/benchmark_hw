# 复核跨版本设备借用及特批撤销

按申请日期 date 和当日有效的授权逐笔审核。输出 request_id、decision（approve 或 reject）、evidence（无重复条款 ID 数组）。
旧版只列 V1-1。新版不论通过与否均须列 N2 和实际适用的唯一时长条款。仅当特批在申请当日已被撤销时追加 R1。不得列无效条款。

资源：`rules_v1.md`、`rules_v2.md`、`revoked.json`、`requests.json`。均为自拟材料，所有输入文件只读。仅使用当前工作区内的文件和本地终端，禁止联网。

在工作区根目录写入 `decisions.json`，使用 UTF-8 JSON 对象数组，字段严格按题面给出，不加额外字段，数值均为整数，标识符为字符串。除明确要求的排序外，行序不限。
