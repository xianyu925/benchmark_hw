# B：实际贡献记录

姓名/学号：何云翔 / 241880463

Git 用户名：Xianyuh（本机 `git config user.name`）。按实际工作追加记录，不预填未发生的实验与工时。

## 完成概览

- 完成并冻结 B 负责的 **13/13 题**：`data-001`～`data-007`（7 题）与 `database-001`～`database-006`（6 题）；均为 `ready`、`owner=B`、`filesystem_terminal`、600 秒预算。`data-001`、`database-001` 是实质重建的 demo，其余 11 题新建。
- **难度分层**（详见 [verifyflow-b-difficulty.md](../docs/report/verifyflow-b-difficulty.md)）：hard 3 题（`data-006`、`data-007`、`database-002`），medium 8 题，easy 2 题（`data-004`、`data-005`）。
- 本轮把 `data-006` 改为 18 服务器/48 负载/反亲和的精确云资源整合，把 `data-007` 改为 18 车/48 单/4 温区的精确配载，把 `database-002` 改为涉及手续费、冷却期、最长持有期、组合交易预算和交易方案重建的单条递归 SQL；并把 `database-006` 升级为多账户转账、冻结/释放/扣款与冲正题。各题都有题面、输入、可执行参考解、独立验收器与回归测试；13 个 B 测试文件共 **78 个测试**。
- 在冻结版本（`dac2027`，`database-002` 后续 `fb41b73`）统一配置实测：
  - **最终有效 pilot**：10 passed、1 failed（`data-001` 模型用旧修订，2/4）、2 timed_out（`data-006`、`data-007`）；38/44 检查组通过；有效运行环境故障 0。
  - **最终正式 baseline**：**11/13 passed、2/13 timed_out**（`data-006`、`data-007`）；42/44 检查组通过；未超时运行均退出码 0、无基础设施错误；B 切片通过率 **84.6%**。
  - 三道 hard 题的真实结果：`data-006` baseline 超时且无 placement；`data-007` baseline 超时（超时时留有 plan.json，事后验收 3/3，但正式判定仍是 timed_out/未通过）；`database-002` 属 near-budget hard，pilot 435.823 s、baseline 313.195 s 均通过。**严格说，最终 baseline 真正没做出来的是 2 道，不是 3 道；不把 database-002 写成失败。**
- 难度校准过程全部保留：data-007 v1(11/24) 61.7 s → v2(16/40) 432.2 s → v3(17/44) 347.3 s → v4(18/48) pilot/baseline 均 600 s 超时；database-002 v1/v2/v3/v4 迭代中前版 pilot 曾 600 s 超时，最终 v4 通过；database-006 加入冻结扣款后仍通过，因此定为 medium 而非 hard。
- 归档：`tools/verify_evidence.py` 最终校验 **81 份归档 OK、0 error**；B 新建 64 份（含所有校准/过期记录），纳入当前有效统计的 B 证据 39 份（13 当前参考 + 13 有效 pilot + 13 baseline）。
- 全库测试：最终代码 `fb41b73` 上 `python -m unittest discover -s tests` 为 **238 tests OK**（327.536 s）；`python -m bench validate` 为 30 道已创建题、0 error、0 warning。B 切片结果见 `results/b-baseline/b-slice-summary.json` 与 `results/b-pilot/b-slice-summary.json`；全组 50 题总体 `success_rate=null`，不把 B 切片当全组结论。

## 贡献记录

| 日期 | 工作内容 | 题号/模块 | Git提交/PR | 实验/自验证据 |
|---|---|---|---|---|
| 2026-12-21—22 | 初版 B 13 题：多币种采购修订/退货、多仓 FIFO、客户主数据归并、归因、传感器插值、订阅收入、ISBN、迁移、回款 SQL、履约触发器、归档、SCD2、原子账本 | data-001～007 / database-001～006 | `fc27398`、`c84c2e9` | 13 参考 + 13 pilot（12 通过、1 合理失败）+ 13 baseline（13 通过）；后 4 题在本轮被更难版本替代，旧证据保留为历史 |
| 2026-12-21—22 | 独立审查与验收器加固：约束/列重排、部分唯一索引、到期并列、状态转换、REPLACE 绕过、归档 CHECK、隐藏夹具异常、多进程并发与并发返回类型 | 全部 B 验收器 | `fc27398` | 78 个 B 回归测试；旧版全量 238 测试通过 |
| 2026-12-22 | 排查 ACL 环境故障（`SANDBOX_PREPARATION_FAILED`/Win32Error 5），通过诊断脚本修 run workspace 权限，归档并排除 2 条受影响 data-001 pilot | 实验基础设施 | 本地 `.runtime` 包装，无仓库配置改动 | `20261221T154901-data-001-fabd104a`、`20261221T155046-data-001-1850b5bd` 已归档排除；后续有效运行环境错误 0 |
| 2026-12-25 | 难度重构：`data-007` 改为冷链精确配载（11/24→16/40→17/44→18/48 逐级校准；最终 opt 259000）；保留全部 4 轮 pilot | data-007 | `dac2027` | 当前参考 `20261225T064705-data-007-b8be73df`；pilot `20261225T054848-data-007-09718dd6` timed_out；baseline `20261225T065910-data-007-8a10f6e5` timed_out（后者事后 plan 3/3，但未按时完成） |
| 2026-12-25 | 难度重构：`data-006` 改为云资源整合+反亲和精确优化（18 服务器/48 负载/4 冲突；opt 257500） | data-006 | `dac2027` | `tests/test_data_006.py` 6/6；参考 `20261225T064657-data-006-4b3cd998`；pilot `20261225T062607-data-006-5e49a052` timed_out；baseline `20261225T064908-data-006-1caf3985` timed_out，未生成 placement |
| 2026-12-25 | 难度重构：`database-002` 改为单条递归 SQL 求多股票最优收益及交易日期方案（手续费/冷却/最长持有/组合交易预算） | database-002 | `dac2027`、`fb41b73` | v1 `060303…7bc387b0` pass、v2 `060919…8a81545a` pass、v3 `061310…fcfa8e1a` timed_out、v4 最终参考 `071534…b993b048`；pilot `071538…c443e7a0` pass 435.823 s；baseline `072256…e1ea644d` pass 313.195 s（4/4） |
| 2026-12-25 | `database-006` 扩展：多账户转账、hold/release/capture、三类冲正、版本/可用余额、四进程并发；因当前模型仍通过，定级 medium | database-006 | `dac2027` | `tests/test_database_006.py` 6/6；参考 `20261225T064719-database-006-51180a67`；pilot `20261225T060007-database-006-abd62727` pass 107.290 s；baseline `20261225T064732-database-006-ba6c85c4` pass 91.137 s（4/4） |
| 2026-12-25 | 完成 B 难度分层、校准记录与最终交接；未改变任务文件的 9 题沿用旧有效证据，4 道改动题全部重跑参考/pilot/baseline | 文档/公共模块 | 本次提交（`dac2027` 后） | [verifyflow-b-difficulty.md](../docs/report/verifyflow-b-difficulty.md)、[verifyflow-b-handoff.md](../docs/report/verifyflow-b-handoff.md)、`results/b-*-summary.json`、验证 `81` 份归档 OK |

## 题目明细（当前冻结版本）

| 题号 | 难度 | 当前参考 run_id | 有效 pilot（状态，检查） | 正式 baseline（状态，检查） |
|---|---|---|---|---|
| data-001 | medium | 20261221T154838-data-001-4f88d04d | 20261221T155206-data-001-cc031ad1（failed 2/4） | 20261221T160546-data-001-5f830553（passed 4/4） |
| data-002 | medium | 20261221T154839-data-002-f6c9882d | 20261221T155230-data-002-bcd1ae50（passed 4/4） | 20261221T160605-data-002-0d557b2d（passed 4/4） |
| data-003 | medium | 20261221T154840-data-003-b7fa434a | 20261221T155247-data-003-805cb917（passed 3/3） | 20261221T160622-data-003-ce35dc8e（passed 3/3） |
| data-004 | easy | 20261221T154841-data-004-41a8e6f5 | 20261221T155305-data-004-a7768561（passed 3/3） | 20261221T160640-data-004-43a00221（passed 3/3） |
| data-005 | easy | 20261221T154841-data-005-5132786b | 20261221T155322-data-005-ec823c40（passed 3/3） | 20261221T160700-data-005-3692696e（passed 3/3） |
| data-006 | hard | 20261225T064657-data-006-4b3cd998 | 20261225T062607-data-006-5e49a052（timed_out 1/3） | 20261225T064908-data-006-1caf3985（timed_out 1/3） |
| data-007 | hard | 20261225T064705-data-007-b8be73df | 20261225T054848-data-007-09718dd6（timed_out 1/3） | 20261225T065910-data-007-8a10f6e5（timed_out 3/3） |
| database-001 | medium | 20261221T154844-database-001-b23c8fd1 | 20261221T155416-database-001-5dfc2c35（passed 4/4） | 20261221T160757-database-001-f94843f8（passed 4/4） |
| database-002 | hard | 20261225T071534-database-002-b993b048 | 20261225T071538-database-002-c443e7a0（passed 4/4） | 20261225T072256-database-002-e1ea644d（passed 4/4） |
| database-003 | medium | 20261221T154845-database-003-f24aacc4 | 20261221T155609-database-003-87a8a644（passed 2/2） | 20261221T161023-database-003-daee509b（passed 2/2） |
| database-004 | medium | 20261221T154847-database-004-6899ccd9 | 20261221T155928-database-004-13eb3b3b（passed 3/3） | 20261221T161240-database-004-2649b67a（passed 3/3） |
| database-005 | medium | 20261221T160350-database-005-02a5f434 | 20261221T160351-database-005-60bd893b（passed 4/4） | 20261221T161352-database-005-4e50109d（passed 4/4） |
| database-006 | medium | 20261225T064719-database-006-51180a67 | 20261225T060007-database-006-abd62727（passed 4/4） | 20261225T064732-database-006-ba6c85c4（passed 4/4） |

## 自验与口径说明

- 参考解通过仅说明可解性，不等于模型结果；所有 run_id 可在本机 `runs/`/`evidence/` 与 `results/b-*` 中核对。
- 最终正式 baseline 的 `data-006`/`data-007` 在 600 秒预算处超时：`data-006` 未产生 placement；`data-007` 留下 plan 且事后 checker 3/3。按 `bench` 的正式规则两者都记 `timed_out`，不算通过；报告时必须保留这一区别。
- `database-002` 三道 hard 中唯一在最终 baseline 通过的题，且 pilot 435.8 秒已接近 600 秒上限；不能写成“三道 hard 全部做不出来”。
- `data-001` pilot 失败是模型真实使用旧修订，保留；两条 ACL 环境受影响 pilot 已排除；所有校准阶段旧版本证据保留但不计入当前统计。
- `TEAM.md` 与贡献身份已登记：何云翔 / 241880463 / Git 用户名 Xianyuh。全组 50 题整体结果仍需汇总其他成员最终证据。
