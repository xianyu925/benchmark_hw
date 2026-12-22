# 安排双设备实验、清洗与复核

为所有实验生成 task_id、start、room，每项恰好一次，行序不限。整数时隙均为左闭右开，任务持续 duration，不可拆分，结束不得晚于 horizon。
每项必须完全落在 [release,deadline) 与人员 availability 的交集内，且使用 rooms 中的房间。所有 after 前置必须在开始时已结束。
同一人员、房间或非空设备不可同时复用。避开设备 maintenance 与房间 closures，缺失的资源无关闭时段。

资源：`spec.json`。均为自拟材料，所有输入文件只读。仅使用当前工作区内的文件和本地终端，禁止联网。

在工作区根目录写入 `schedule.json`，使用 UTF-8 JSON 对象数组，字段严格按题面给出，不加额外字段，数值均为整数，标识符为字符串。任意可行方案均可，无需优化。
