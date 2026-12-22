# VerifyFlow-50：成员 B（data / database）交付与统稿素材

日期：2026-12-22（Asia/Shanghai）。工作分支：`work/member-b`。任务冻结提交：`fc27398`；`database-005` 口径修订提交：`c84c2e9`。

## 1. 交付范围

- 13/13 道题达到 `ready`、`owner=B`、`filesystem_terminal`、600 秒预算；`data-001` 与 `database-001` 是实质重建，其余 11 题新建。
- 每题均有 `PROMPT.md`、`task.json`、只读初始 `input/`、`reference/solve.py`、独立 `verify.py`；另有 13 个独立回归测试文件，共 78 个测试（每题 6 个）。
- 核心提交 `fc27398` 新增/重写了 92 个受版本控制文件；`c84c2e9` 仅调整 `database-005` 的口径（允许无害辅助表）及对应题面/验收器。

### 1.1 题名与能力标签

| 题号 | 题名 | 能力标签 |
|---|---|---|
| data-001 | 多币种采购订单修订、退货冲销与异常对账 | information_integration, temporal_reasoning, constraint_following, execution_verification |
| data-002 | 多仓库存批次 FIFO 核销与结存 | information_integration, temporal_reasoning, state_invariant_reasoning, execution_verification |
| data-003 | 多渠道客户主数据归并与冲突消解 | information_integration, constraint_following, cross_file_reasoning, execution_verification |
| data-004 | 广告转化归因：触点去重、时区窗口与择优规则 | information_integration, temporal_reasoning, constraint_following, execution_verification |
| data-005 | 传感器温标换算、修订清洗与缺口插值 | information_integration, temporal_reasoning, constraint_following, execution_verification |
| data-006 | 订阅合同变更、撤销与按日收入确认 | information_integration, temporal_reasoning, constraint_following, execution_verification |
| data-007 | 馆藏 ISBN 校验、十转十三与跨馆聚合 | information_integration, constraint_following, state_invariant_reasoning, execution_verification |
| database-001 | 遗留订单库规范化迁移、派生总额与可重放脚本 | state_preservation, schema_design, constraint_following, execution_verification |
| database-002 | SQLite 回款池按到期顺序核销报表 | information_integration, cross_file_reasoning, constraint_following, execution_verification |
| database-003 | SQLite 订单履约触发器、库存守恒与只追加审计 | state_preservation, schema_design, constraint_following, execution_verification |
| database-004 | SQLite 冷热事件归档、级联搬迁与只读保全 | state_preservation, temporal_reasoning, schema_design, execution_verification |
| database-005 | SQLite 客户快照拉链历史（SCD Type 2） | information_integration, temporal_reasoning, state_invariant_reasoning, execution_verification |
| database-006 | SQLite 原子批量入账、持久幂等与并发串行 | state_preservation, constraint_following, cross_file_reasoning, execution_verification |

## 2. 实验设置与结果口径

- 配置：`experiments/dsh-flash.json`，`deepseek-official / deepseek-flash`，配置记录模型版本为 `DeepSeek-V4.1-Flash-1017`，框架为 DSH `0.3.0-rc.1`，high reasoning，600 秒预算，temperature/seed 保持默认（`null`）。
- 参考解：当前任务指纹下 **13/13** 通过，仅证明可解性。
- 有效 pilot：带 `--pilot` 的真实 DSH 运行共 13 条，**12/13 通过**（data 6/7，database 6/6），共 42/44 个检查组通过，所有有效 pilot 均退出码 0、未超时、轨迹格式有效且无基础设施错误。
- 正式 baseline：不带 `--pilot`、每题一次的真实 DSH 运行共 13 条，**13/13 通过**，共 **44/44** 个检查组通过（data 7/7，database 6/6），退出码均 0、未超时、轨迹格式有效、无基础设施错误。
- 本机 `results/b-baseline/summary.json` 的全库 `success_rate=null`（其他成员题目本机未运行）；`results/b-baseline/b-slice-summary.json` 与 `results/b-pilot/b-slice-summary.json` 给出仅 B 的切片口径，分别为 13/13 与 12/13。

### 2.1 有效 pilot 明细

| 题号 | 有效 pilot run_id | 结果 | 检查组 | 耗时/s | 事件数 | 工具调用 |
|---|---|---|---:|---:|---:|---:|
| data-001 | 20261221T155206-data-001-cc031ad1 | failed | 2/4 | 11.899 | 28 | 7 |
| data-002 | 20261221T155230-data-002-bcd1ae50 | passed | 4/4 | 14.286 | 31 | 7 |
| data-003 | 20261221T155247-data-003-805cb917 | passed | 3/3 | 15.422 | 27 | 5 |
| data-004 | 20261221T155305-data-004-a7768561 | passed | 3/3 | 14.373 | 34 | 7 |
| data-005 | 20261221T155322-data-005-ec823c40 | passed | 3/3 | 15.033 | 27 | 5 |
| data-006 | 20261221T155339-data-006-f88732b5 | passed | 3/3 | 13.362 | 29 | 6 |
| data-007 | 20261221T155355-data-007-cb6114b1 | passed | 3/3 | 15.740 | 27 | 5 |
| database-001 | 20261221T155416-database-001-5dfc2c35 | passed | 4/4 | 79.867 | 104 | 21 |
| database-002 | 20261221T155539-database-002-4d2eef10 | passed | 4/4 | 28.002 | 52 | 10 |
| database-003 | 20261221T155609-database-003-87a8a644 | passed | 2/2 | 195.905 | 178 | 34 |
| database-004 | 20261221T155928-database-004-13eb3b3b | passed | 3/3 | 106.765 | 133 | 25 |
| database-005 | 20261221T160351-database-005-60bd893b | passed | 4/4 | 97.462 | 125 | 24 |
| database-006 | 20261221T160228-database-006-f0ad13f6 | passed | 4/4 | 50.405 | 38 | 6 |

### 2.2 正式 baseline 明细

| 题号 | 当前参考 run_id | 正式 baseline run_id | 结果 | 检查组 | 耗时/s | 事件数 | 工具调用 |
|---|---|---|---|---:|---:|---:|---:|
| data-001 | 20261221T154838-data-001-4f88d04d | 20261221T160546-data-001-5f830553 | passed | 4/4 | 16.276 | 35 | 9 |
| data-002 | 20261221T154839-data-002-f6c9882d | 20261221T160605-data-002-0d557b2d | passed | 4/4 | 14.515 | 31 | 7 |
| data-003 | 20261221T154840-data-003-b7fa434a | 20261221T160622-data-003-ce35dc8e | passed | 3/3 | 15.923 | 27 | 5 |
| data-004 | 20261221T154841-data-004-41a8e6f5 | 20261221T160640-data-004-43a00221 | passed | 3/3 | 14.992 | 34 | 7 |
| data-005 | 20261221T154841-data-005-5132786b | 20261221T160700-data-005-3692696e | passed | 3/3 | 15.457 | 27 | 5 |
| data-006 | 20261221T154842-data-006-98d4d006 | 20261221T160718-data-006-403feb13 | passed | 3/3 | 13.539 | 22 | 4 |
| data-007 | 20261221T154843-data-007-2adb906b | 20261221T160734-data-007-0b827c36 | passed | 3/3 | 17.706 | 18 | 2 |
| database-001 | 20261221T154844-database-001-b23c8fd1 | 20261221T160757-database-001-f94843f8 | passed | 4/4 | 114.731 | 153 | 29 |
| database-002 | 20261221T154845-database-002-c4f0b9fb | 20261221T160955-database-002-c359bc3e | passed | 4/4 | 25.521 | 28 | 4 |
| database-003 | 20261221T154845-database-003-f24aacc4 | 20261221T161023-database-003-daee509b | passed | 2/2 | 131.090 | 133 | 25 |
| database-004 | 20261221T154847-database-004-6899ccd9 | 20261221T161240-database-004-2649b67a | passed | 3/3 | 69.192 | 113 | 21 |
| database-005 | 20261221T160350-database-005-02a5f434 | 20261221T161352-database-005-4e50109d | passed | 4/4 | 65.236 | 128 | 24 |
| database-006 | 20261221T154848-database-006-2b3c8863 | 20261221T161500-database-006-001a8fec | passed | 4/4 | 28.643 | 28 | 4 |

baseline 耗时均值 41.755 s、中位数 17.706 s、范围 13.539–131.090 s；pilot 耗时均值 50.655 s、中位数 15.740 s、范围 11.899–195.905 s。

## 3. 环境事件、修订与保留的失败证据

1. **ACL 环境故障（最终有效运行已消除）。** 前两次 `data-001` pilot `20261221T154901-data-001-fabd104a` 与 `20261221T155046-data-001-1850b5bd` 的 checker 均为 4/4 通过，但轨迹中 `tool_result` 含 `SANDBOX_PREPARATION_FAILED`：DSH 对本次 run 的 `workspace` 执行 `grantWrite` 时 `SetNamedSecurityInfoW` 返回 Win32Error 5。两者均已归档并从有效结果排除。按项目 `diagnose-windows-sandbox-acl` 诊断脚本检查发现这些新目录缺少当前用户的 `WRITE_OWNER`；对每个新准备 run 的 `run` 目录与 `workspace` 运行该脚本并验证授权后，使用当前账户具有继承 FullControl 的系统 `TEMP`；有效 pilot/baseline 各 13 条均无基础设施错误。诊断报告、DACL 备份与恢复脚本保存在本机 `.runtime/acl-repair/`。本会话使用的 `.runtime/run_agent_with_acl_fix.py` 是未提交的本地启动包装，不改变任务、配置、checker 或 DSH 版本。
2. **`data-001` 的有效失败样本。** 有效 pilot `20261221T155206-data-001-cc031ad1` 环境干净但只通过 2/4。轨迹显示模型读取了全部四个输入后，仍把 `P1001` 的旧修订（1 box）当成最终订单，写成 `ordered_pcs=10`、金额 `"132.72"`，而题面规定最新 `updated_at` 为 2 boxes（20 pcs），应为 `322.32`；`ledger` 与 `summary` 因此失败。该失败已保留；同题随后正式 baseline 为 4/4，未挑选或替换正式结果。
3. **`database-005` 的验收器口径修订。** 修订前 pilot `20261221T160117-database-005-156a3daf` 的 `history.sql` 重放、隐藏夹具与 10 条历史行均正确，但工作副本留下 `test_tmp(x)` 辅助表；旧验收器要求表集合精确等于两张表而拒绝。题面当时未禁止辅助表，因此这是验收器过严。提交 `c84c2e9` 明确允许无害辅助表并改为只要求必需表存在；修订前运行、旧参考 `20261221T154847-database-005-d3a65921` 均已归档，仅作历史/过期材料。修订后重跑参考 `20261221T160350-database-005-02a5f434`、pilot `20261221T160351-database-005-60bd893b` 与 baseline `20261221T161352-database-005-4e50109d`，全部通过。
4. 用于报告的轨迹案例可直接取：`data-001` pilot 的过期修订误用（失败分析）、`database-003` 正式 baseline（高工具/事件量、131.090 s）、`database-005` 修订前 pilot（验收器校准与临时表清理）或 `data-007` baseline（2 次工具调用、18 条事件）。原始轨迹位于 `runs/<run_id>/trace/` 与对应 `evidence/<run_id>/trace/`。

## 4. 测试、归档与复现

- `python -m bench validate`：`Validated 30 tasks; 0 errors; 0 warnings.`（本机分支仅 A/B 共 30 题已创建；不等于 50 题最终提交通过）。
- `python -m unittest discover -s tests`：**Ran 238 tests in 226.238s, OK**；其中 B 的 `tests/test_data_*.py` 42 项、`tests/test_database_*.py` 36 项，合计 78 项。
- 参考解：当前版本 13/13 通过；纳入当前有效统计的 B 证据 = 13 参考 + 13 有效 pilot + 13 baseline = 39 份。B 共创建 43 份归档（另含 2 条环境受影响 pilot、1 条修订前 pilot、1 个旧参考）；`tools/verify_evidence.py` 全库 **60 份 OK、0 error**。
- 参考解复现（逐题执行，而非用 `--all` 代替）：

```powershell
python -m bench validate
python -m unittest discover -s tests -v
python -m bench reference data-001
# data-002…data-007、database-001…database-006 同理逐题运行
```

- 常规 Agent 运行命令为 `python -m bench run-agent <task_id> --config experiments/dsh-flash.json --pilot` 与去掉 `--pilot` 的正式 baseline。本机当前嵌套环境因上述 ACL 问题，启动真实运行前需先修复新 run 的 workspace/run 目录权限；不要将本地 wrapper 视为题目材料或把环境受影响尝试计入模型成绩。
- B 的公开模块交付：`contributions/B.md` 记录实际提交与证据；本文件提供题名、能力标签、逐题指标、run_id、失败与修订口径，供报告统稿。`TEAM.md` 登记成员 B 身份为：何云翔 / 241880463 / Git 用户名 Xianyuh。

## 5. 局限

- 本文件只覆盖成员 B 的 data/database 13 题；不声称全组 50 题已完成或全库通过率有效。`results/b-baseline/summary.json` 的 `success_rate=null` 正是全库未齐；B 切片结果单独保存在 `b-slice-summary.json`。
- pilot 不是正式 baseline；`data-001` 的有效 pilot 失败不能因后续 baseline 通过而删除。两条 ACL 环境失败与一条 `database-005` 修订前运行也不能计为有效模型结果。
- A 的正式运行材料不在本机 `runs/` 中，故本机全库报告把 A 题标为未运行/过期；全组终稿需在合入所有成员本地证据后重新生成，并按 A 的 `editorial-checklist.md` 汇总。
