# B：实际贡献记录

姓名/学号：何云翔 / 241880463

Git 用户名：Xianyuh（本机 `git config user.name`）。按实际工作追加记录，不预填未发生的实验与工时。

## 完成概览

- 完成并冻结 B 负责的 **13/13 题**：`data-001`～`data-007`（7 题）与 `database-001`～`database-006`（6 题）；均为 `ready`、`owner=B`、`filesystem_terminal`、600 秒预算。
- `data-001` 与 `database-001` 是对原过简 demo 的实质替换，其余 11 题新建；13 题主题、规则、输入输出和操作流程各不相同，覆盖多币种/退货、FIFO、实体归并、时区归因、温标插值、收入确认、ISBN 聚合，以及规范化迁移、SQL 报表、触发器、冷热归档、SCD2、事务化并发入账。
- 每题提供 `PROMPT.md`、`task.json`、全新夹具 `input/`、可执行 `reference/solve.py`、独立 `verify.py`；新增 13 个回归测试文件，共 **78** 个测试（每题 6 个），覆盖参考解、合法格式/顺序或独立 SQL/锁定策略变体、反例、损坏输出、只读破坏及隐藏夹具/并发场景。
- 代码冻结于 `work/member-b` 的 `fc27398`；`database-005` 经 pilot 反馈后放宽无害辅助表限制并明确题面，提交 `c84c2e9`。最终全量测试 **238/238 通过**（226.238 秒）；`python -m bench validate` 为 30 道已创建题、0 error、0 warning；13 个当前版本参考解全部通过并归档。
- 统一配置 `experiments/dsh-flash.json` 下，**13 条最终有效 pilot** 均无基础设施错误：12 条通过、`data-001` 合理失败（模型选用了被取代的旧订单修订）；**13 条正式 baseline** 全部通过，合计 **44/44 个检查**，无超时、无退出码异常、无 `SANDBOX_PREPARATION_FAILED` / `SEARCH_FAILED`。B 切片 baseline 13/13（data 7/7，database 6/6），pilot 12/13。
- 保留并归档所有异常与修订记录：2 条 ACL 环境受影响 pilot、1 条 `database-005` 修订前 pilot、1 个已被新参考解替代的旧 `database-005` 参考运行。`tools/verify_evidence.py` 最终校验 **60** 份归档全部通过，其中 B 新建 43 份、纳入当前有效统计的 B 证据 39 份（13 参考 + 13 有效 pilot + 13 baseline）。
- 运行、汇总与审计保存在本机被 Git 忽略的 `runs/`、`evidence/`、`results/b-*`；供报告统稿的材料见 [verifyflow-b-handoff.md](../docs/report/verifyflow-b-handoff.md)。

## 贡献记录

| 日期 | 工作内容 | 题号/模块 | Git提交/PR | 实验/自验证据 |
|---|---|---|---|---|
| 2026-12-21—22 | 重建多币种采购题：订单/退货修订、时区比较、汇率生效日、异常优先级、退货单位换算与 HALF_UP；三个输出 + 只读输入约束 | data-001 | `fc27398` | `tests/test_data_001.py` 6/6；参考 `20261221T154838-data-001-4f88d04d`；有效 pilot `20261221T155206-data-001-cc031ad1`（failed 2/4，模型选旧修订）；baseline `20261221T160546-data-001-5f830553`（passed 4/4） |
| 2026-12-21—22 | 新建多仓批次库存题：绝对时刻、同刻入库优先、ID 破平、整笔拒绝不追溯、跨批 FIFO 与零结存保留 | data-002 | `fc27398` | `tests/test_data_002.py` 6/6；参考 `20261221T154839-data-002-f6c9882d`；pilot `20261221T155230-data-002-bcd1ae50`；baseline `20261221T160605-data-002-0d557b2d`（4/4） |
| 2026-12-21—22 | 新建多渠道客户主数据题：NFKC/邮箱/电话规范化、有效标识传递归并、主记录优先与拒绝记录 | data-003 | `fc27398` | `tests/test_data_003.py` 6/6；参考 `20261221T154840-data-003-b7fa434a`；pilot `20261221T155247-data-003-805cb917`；baseline `20261221T160622-data-003-ce35dc8e`（3/3） |
| 2026-12-21—22 | 新建广告归因题：JSONL 隔离、有效 ID 去重、时区绝对时刻、点击/浏览窗口、渠道排除与三次择优 | data-004 | `fc27398` | `tests/test_data_004.py` 6/6；参考 `20261221T154841-data-004-41a8e6f5`；pilot `20261221T155305-data-004-a7768561`；baseline `20261221T160640-data-004-43a00221`（3/3） |
| 2026-12-21—22 | 新建传感器时序题：修订选择、C/F/K 精确换算、越界/非法隔离、槽位均值、最大缺口线性插值与 HALF_UP | data-005 | `fc27398` | `tests/test_data_005.py` 6/6；参考 `20261221T154841-data-005-5132786b`；pilot `20261221T155322-data-005-ec823c40`；baseline `20261221T160700-data-005-3692696e`（3/3） |
| 2026-12-21—22 | 新建订阅收入题：修订、最早取消、同日变更提交时间优先、取消后变更不生效、按日精确累加后取整到分 | data-006 | `fc27398` | `tests/test_data_006.py` 6/6；参考 `20261221T154842-data-006-98d4d006`；pilot `20261221T155339-data-006-f88732b5`；baseline `20261221T160718-data-006-403feb13`（3/3） |
| 2026-12-21—22 | 新建馆藏目录题：ISBN-10/13 校验、X 校验位、十转十三、979 保留、代表馆藏与跨馆聚合、withdrawn 忽略 | data-007 | `fc27398` | `tests/test_data_007.py` 6/6；参考 `20261221T154843-data-007-2adb906b`；pilot `20261221T155355-data-007-cb6114b1`；baseline `20261221T160734-data-007-0b827c36`（3/3） |
| 2026-12-21—22 | 重建遗留订单库迁移题：邮箱规范化合并、最小 ID、旧 ID 映射、UTC 规范时间、明细与重算总额、四表约束、重放脚本与约束探针 | database-001 | `fc27398` | `tests/test_database_001.py` 6/6；参考 `20261221T154844-database-001-b23c8fd1`；pilot `20261221T155416-database-001-5dfc2c35`；baseline `20261221T160757-database-001-f94843f8`（4/4） |
| 2026-12-21—22 | 新建 SQL 回款核销报表题：截至日、客户回款池、按到期日与 invoice_id 核销、状态/账龄；隐藏多夹具防硬编码 | database-002 | `fc27398` | `tests/test_database_002.py` 6/6；参考 `20261221T154845-database-002-c4f0b9fb`；pilot `20261221T155539-database-002-4d2eef10`；baseline `20261221T160955-database-002-c359bc3e`（4/4） |
| 2026-12-21—22 | 新建订单状态机触发器题：仅 new 初始、不可变字段、合法转换、库存/版本原子守恒、只追加事件、禁止 DELETE/REPLACE 绕过 | database-003 | `fc27398` | `tests/test_database_003.py` 6/6；参考 `20261221T154845-database-003-f24aacc4`；pilot `20261221T155609-database-003-87a8a644`；baseline `20261221T161023-database-003-daee509b`（2/2） |
| 2026-12-21—22 | 新建冷热事件归档题：绝对时刻截止、事件/备注级联搬迁、同构归档表、CHECK、批次统计、只读归档且热表可写、重放 | database-004 | `fc27398` | `tests/test_database_004.py` 6/6；参考 `20261221T154847-database-004-6899ccd9`；pilot `20261221T155928-database-004-13eb3b3b`；baseline `20261221T161240-database-004-2649b67a`（3/3） |
| 2026-12-21—22 | 新建 SCD Type 2 历史题：乱序输入、最大连续相同版本、A→B→A 分段、valid_to/current、表结构/CHECK/快照保护与隐藏夹具 | database-005 | `fc27398`、`c84c2e9` | `tests/test_database_005.py` 6/6；修订前 pilot `20261221T160117-database-005-156a3daf` 触发验收口径修订；当前参考 `20261221T160350-database-005-02a5f434`；当前 pilot `20261221T160351-database-005-60bd893b`（4/4）；baseline `20261221T161352-database-005-4e50109d`（4/4） |
| 2026-12-21—22 | 新建原子入账模块题：事件规范化、单事务顺序处理、持久幂等、冲突/透支整批回滚、ValueError、多进程 BEGIN IMMEDIATE 串行与输入不变 | database-006 | `fc27398` | `tests/test_database_006.py` 6/6；参考 `20261221T154848-database-006-2b3c8863`；pilot `20261221T160228-database-006-f0ad13f6`；baseline `20261221T161500-database-006-001a8fec`（4/4） |
| 2026-12-22 | 独立只读审查与验收器加固：修复重排列/删 CHECK/部分唯一索引绕过、到期并列破平夹具、状态转换全覆盖、REPLACE 绕过、归档 CHECK 与热表可写探针、隐藏夹具异常未置失败、多进程并发与并发返回类型 | 全部 B 验收器 | `fc27398` | B 回归测试 78/78；全库 238/238；当前参考解 13/13 |
| 2026-12-22 | 排查真实 pilot 的 ACL 故障：`SANDBOX_PREPARATION_FAILED`（`grantWrite(workspace)` Win32Error 5）；使用 `diagnose-windows-sandbox-acl` 诊断并逐次修复新准备 run 的 workspace/run 目录写入权限，保留诊断备份与恢复脚本；用默认系统 TEMP | 实验基础设施 | 无仓库配置改动；本地 `.runtime/run_agent_with_acl_fix.py` 仅作会话启动包装 | 受影响并排除的 pilot `20261221T154901-data-001-fabd104a`、`20261221T155046-data-001-1850b5bd`；修复后有效 pilot/baseline 各 13 条均 0 个基础设施错误；`results/b-audit/b-slice-audit.json` |
| 2026-12-22 | 记录 `database-005` pilot 反馈：工作副本留下无害辅助表 `test_tmp`，题面未禁止却被旧验收器精确表集合误拒；放宽为必需表存在并明确允许辅助表，重跑参考/pilot/随后 baseline | database-005 | `c84c2e9` | 修订前记录已归档并标注过期；修订后参考、pilot、baseline 全通过 |
| 2026-12-22 | 生成 B 切片 pilot/baseline/reference 汇总、环境审计切片和报告统稿材料；更新 A 维护清单中的 B 状态 | 公共模块：数据规范、质量与实验汇总 | 本次文档提交 | `results/b-pilot/b-slice-summary.json`、`results/b-baseline/b-slice-summary.json`、`results/b-audit/b-slice-audit.json`、`docs/report/verifyflow-b-handoff.md` |

## 自验与实验口径说明

- 参考解通过只说明可解性，不是模型基线；13 个参考解均使用各自最新任务指纹重跑并归档。`database-005` 的旧参考运行 `20261221T154847-database-005-d3a65921` 因题目后续修订已过期，仅作为历史材料保留。
- 有效 pilot 为统一配置下带 `--pilot` 的真实 DSH 运行，当前版本 13 条：data 6/13 通过、database 6/6 通过，共 12/13。`data-001` 的 pilot `20261221T155206-data-001-cc031ad1` 退出码 0、轨迹有效、环境错误 0；模型在读取修订后仍把 `P1001` 写成旧修订的 `ordered_pcs=10`（应为 20），导致 `ledger` 与 `summary` 失败，属于保留的有效失败样本，未挑选重跑。
- 正式 baseline 为冻结版本 `fc27398`（database-005 为 `c84c2e9`）下每题一次、无 `--pilot` 的真实运行：13/13 通过、44/44 检查、无超时/退出码异常/基础设施错误。`bench report` 因本机未加载其他成员运行而使全库总体 `success_rate=null`；B 切片通过率为 baseline 13/13、pilot 12/13，不得写成全组 50 题结果。
- 两次 ACL 环境受影响 pilot 的 checker 验收虽为 4/4，但轨迹含 `SANDBOX_PREPARATION_FAILED`，已归档并排除。另有 `database-005` 修订前 pilot 因验收器口径过严而未计为有效；修订后已重跑。
- 最终验证命令与结果：`python -m bench validate` → 30 题、0 error、0 warning；`python -m unittest discover -s tests` → 238 tests OK（226.238 s）；`tools/verify_evidence.py` → 60 份归档 OK、0 error。
- `data-001`、`database-001` 是重建 demo，其余 11 题为新题；所有题面、输入、参考解、验收器与测试已提交到 `work/member-b`。成员 B 的身份已登记为：何云翔 / 241880463 / Git 用户名 Xianyuh。
