# 复算服务台首次响应时效

重建各工单从创建到首次人工回复的服务计时。输出 id、elapsed（实际计费分钟）、deadline（适用限时分钟）、status（ON_TIME、LATE、OPEN 或 OVERDUE）。无需导出时间线。

资源：`sla.md`、`calendar.json`、`tickets.json`、`events.json`。均为自拟材料，所有输入文件只读。仅使用当前工作区内的文件和本地终端，禁止联网。

在工作区根目录写入 `response.json`，使用 UTF-8 JSON 对象数组，字段严格按题面给出，不加额外字段，数值均为整数，标识符为字符串。除明确要求的排序外，行序不限。
