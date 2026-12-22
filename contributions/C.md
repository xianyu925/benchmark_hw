# 成员 C · 加强版验证记录

方丁龙 · 241880393 · vincent123421 · 2026-12-22

基于原版 6cbed8f，在独立分支 work/member-c-hard 开发。用 Codex 辅助出题、编程和验证。加强版题目提交为 2f8fa38。全部 12 题均为 draft，已完成一次真实试跑。原版的模型成绩与归档不适用于本版。

原版两道 001 扩写自仓库示例，另十道为自行设计。本版保留第一阶段，新增第二阶段。模型须保留原始交付物，并生成 review.json。两个阶段分开计分，全部检查通过才算整题成功。

## 题目变化

| 题号 | 第二阶段 | 新增判断 |
|---|---|---|
| [documents-001](../tasks/documents/documents-001/PROMPT.md) | 追溯授权修订与占用冲突 | 按更正后的日期重审并识别占用冲突，制度不符与设备占用分开判定 |
| [documents-002](../tasks/documents/documents-002/PROMPT.md) | 撤销历史决议并反查字段来源 | 按逆向撤销链筛选通知，再正向重放事件，逐字段追溯来源 |
| [documents-003](../tasks/documents/documents-003/PROMPT.md) | 重放冲销并追缴跨人重复报销 | 按最终票据快照重新核销，计算跨人退款与追缴差额 |
| [documents-004](../tasks/documents/documents-004/PROMPT.md) | 推算跨项目关联档案最早销毁日 | 传播跨项目依赖，遇到重叠冻结继续顺延 |
| [documents-005](../tasks/documents/documents-005/PROMPT.md) | 在供应商限额和联采折扣下重新定标 | 同时考虑七个标包、供应商配额、冲突与组合优惠，按四级目标定标 |
| [documents-006](../tasks/documents/documents-006/PROMPT.md) | 重建升级后服务时钟与超时窗口 | 在优先级变化、日历、中断与重叠暂停下找出首次超限分钟 |
| [planning-001](../tasks/planning/planning-001/PROMPT.md) | 优化四人实验的完工时间和场地费 | 12 项任务，先最早完工，再最低场地费 |
| [planning-002](../tasks/planning/planning-002/PROMPT.md) | 优化十二站取送与载货里程 | 12 站取送，先最早返站，再最低载货里程 |
| [planning-003](../tasks/planning/planning-003/PROMPT.md) | 平衡夜班人数与组长负担 | 10 班排班，先降低个人夜班峰值，再平衡组长次数 |
| [planning-004](../tasks/planning/planning-004/PROMPT.md) | 优化冷链装箱费用和冷箱占用 | 13 件货物与 6 个箱，先降低运费，再减少冷箱浪费 |
| [planning-005](../tasks/planning/planning-005/PROMPT.md) | 优化多批次上线峰值与累计等待 | 16 个组件分 6 波上线，先降低容量峰值，再缩短加权等待 |
| [planning-006](../tasks/planning/planning-006/PROMPT.md) | 优化四周补货现金流与仓储压力 | 从 7 天扩至 28 天，先最低订货费用，再最低累计库存 |

## 规划题核对结果

验收器重算候选方案的可行性和指标。对于这组固定输入，最优值与计数存于验收器。独立核算脚本不调用参考解，使用另一种搜索顺序或状态表示验证常量。文档题按固定材料逐项标注，修改输入后须同步复核答案。

| 题号 | 可行数 | 两级最优值 | 并列最优数 | 独立核对方法 |
|---|---:|---|---:|---|
| planning-001 | 4,608 | [14, 52] | 24 | 按可选时间与房间数排序并逐步排除冲突 |
| planning-002 | 18 | [50, 96] | 1 | 逐站扩展已取、待送状态 |
| planning-003 | 26 | [3, 34] | 20 | 倒排无序搭档，再展开组长角色 |
| planning-004 | 13,052 | [24, 12] | 2 | 枚举各箱可容纳的货品集合，按位掩码划分 |
| planning-005 | 43 | [10, 133] | 11 | 逐批选择满足前置条件的组件子集 |
| planning-006 | 1,082,248,262,086 | [255, 166] | 1 | 以到货日为索引，按库存合并等价前缀 |

## 离线证据

12 份参考解与 12 份正确样例通过，12 份仅第二阶段出错的反例均正常判错。所有规划题的正确样例由独立核算程序生成。文档题第二阶段的正确样例来自人工规则标注表，与验收器共用标注，另由参考程序从输入计算核对。装箱题单独测试两种并列最优解均通过、可行但次优的方案失败。

初测发现 documents-006 的 T4 标注未正确扣除中断时间。复核为 15 分钟普通优先级加上 115 分钟双倍扣点，合计 245 点，已更正并重测。早期实验排程的维护窗口导致无可行排程，已调整后再次穷举。

结构校验通过，C 专项测试 3 项和框架示例测试 19 项均通过。未重跑其他成员的专项测试。压缩包附 [36 条归档索引](../results/c-offline/index.json)、[运行明细](../results/hard/records.csv) 和离线日志。

## 真实模型试跑

2026-12-22 在 cebf4f6 上使用隔离配置试跑加强版各题一次。文档 6/6，规划 6/6。详见[完整报告](../docs/C-pilot.md)和[运行索引](../results/c-pilot/comparison.csv)。正式实验尚未启动。

## 本地复核

在仓库根目录执行以下命令，Python 3.11 以上即可，无需密钥。

~~~powershell
py -3.13 -B -m bench validate
py -3.13 -B -m unittest discover -s tests -p test_member_c.py -v
py -3.13 -B -m unittest discover -s tests -p test_demo.py -v
py -3.13 -B tools/verify_c_counts.py
py -3.13 -B tools/verify_evidence.py
~~~

重新生成离线记录可执行 py -3.13 -B tools/check_member_c.py。该命令会更新离线索引。原版模型结果不可沿用，正式冻结和评测前须与组员确认统一配置。
