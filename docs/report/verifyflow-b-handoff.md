# VerifyFlow-50：成员 B（data / database）交付与统稿素材

日期：2026-12-25（Asia/Shanghai）。工作分支：`work/member-b`。
难度重构代码提交：`dac2027`；`database-002` 组合预算加固：`fb41b73`。难度分层与校准过程见 [verifyflow-b-difficulty.md](verifyflow-b-difficulty.md)。

## 1. 交付概况

- 13/13 道题 `ready`、`owner=B`、`filesystem_terminal`、600 秒预算；A、B 共 26 道 ready 题。
- 题目分层：**hard 3 题**（`data-006`、`data-007`、`database-002`），medium 8 题（`data-001`～`data-003`、`database-001`、`database-003`～`database-006`），easy 2 题（`data-004`、`data-005`）。
- 为达到难度目标，本轮把 `data-006`、`data-007`、`database-002` 实质改造成 hard；`database-006` 升级为多账户转账/冻结扣款/冲正题但当前模型仍能完成，定为 medium。其余 9 题未改任务文件，沿用上一冻结轮仍匹配当前任务/框架/配置指纹的参考解、pilot 与 baseline；改变的四题使用 2026-12-25 新跑结果。
- `data-001`/`database-001` 仍是重建 demo；每题均保留 `PROMPT.md`、`task.json`、`input/`、`reference/solve.py`、`verify.py` 与独立回归测试。13 个 B 测试文件共 78 项。

### 1.1 当前题名、难度与核心难点

| 题号 | 题名 | 难度 | 核心难点 |
|---|---|---|---|
| data-001 | 多币种采购订单修订、退货冲销与异常对账 | medium | 修订、退货、汇率、异常优先级与 HALF_UP |
| data-002 | 多仓库存批次 FIFO 核销与结存 | medium | 时区排序、同刻规则、整笔拒绝、跨批 FIFO |
| data-003 | 多渠道客户主数据归并与冲突消解 | medium | NFKC、传递归并、主记录优先级 |
| data-004 | 广告转化归因：触点去重、时区窗口与择优规则 | easy | 逐行隔离、时区窗口、点击/浏览择优 |
| data-005 | 传感器温标换算、修订清洗与缺口插值 | easy | 温标换算、异常优先级、均值与缺口插值 |
| data-006 | 多租户云资源整合与反亲和最小成本 | **hard** | 18 服务器 / 48 负载、容量+分区+反亲和、全局最优组合优化 |
| data-007 | 多温区订单精确配载与最小成本 | **hard** | 18 车 / 48 单 / 4 温区、多维容量与全局最小固定成本 |
| database-001 | 遗留订单库规范化迁移、派生总额与可重放脚本 | medium | 规范化合并、映射、UTC、约束与重放 |
| database-002 | SQLite 单语句：最多 K 笔交易的最大收益报表 | **hard** | 单条递归 SQL、手续费/冷却/持有期、组合交易预算、最优交易日期方案 |
| database-003 | SQLite 订单履约触发器、库存守恒与只追加审计 | medium | 状态机、库存/版本原子变更、只追加与 REPLACE 防护 |
| database-004 | SQLite 冷热事件归档、级联搬迁与只读保全 | medium | 绝对时刻、父子搬迁、READ-ONLY 与校验 |
| database-005 | SQLite 客户快照拉链历史（SCD Type 2） | medium | 窗口分段、改回旧值、隐藏夹具与重放 |
| database-006 | SQLite 多账户转账、资金冻结扣款与并发结算 | medium | hold/release/capture、冲正、版本/可用余额、四进程并发 |

## 2. 最终实验口径与结果

配置：`experiments/dsh-flash.json`（`deepseek-official / deepseek-flash`，配置记录版本 `DeepSeek-V4.1-Flash-1017`，DSH `0.3.0-rc.1`，high reasoning，600 秒，temperature/seed 默认 `null`）。正式判定仍然来自 `bench run-agent`：只有 `exit_code=0`、未超时、checker 全过且轨迹有效才算 `passed`。

- **最终有效 pilot（13 条）**：`passed 10`、`failed 1`、`timed_out 2`；38/44 检查组通过；所有有效 pilot 的 `SANDBOX_PREPARATION_FAILED`/`SEARCH_FAILED` 计数为 0。
  - `data-001`：有效失败，模型误用被取代的旧订单修订（2/4）。
  - `data-006`、`data-007`：600 秒超时，未在预算内完成。
  - 其余 10 题通过。
- **最终正式 baseline（13 条）**：**`passed 11`、`timed_out 2`**；42/44 检查组通过；B 切片通过率 **84.6%**；所有退出码 0/超时分类已核对，无基础设施错误。
  - `data-006`：`timed_out`，600.187 s，checker 1/3（未生成 `placement.json`）。
  - `data-007`：`timed_out`，600.237 s；超时时留下 `plan.json`，**事后**验收 3/3 通过，但 `run-agent` 判定仍为 `timed_out`/失败，不能改写为通过。
  - `database-002`：hard（near-budget），但最终 pilot 435.823 s、baseline 313.195 s 均通过（4/4）。它不是最终 baseline 的失败题。
  - 其余 10 题通过。data baseline 5/7 通过、database baseline 6/6 通过；B 切片总体 11/13，**不是全组 50 题结果**。
- 本机全库 `bench report` 因其他成员任务本机未运行/无对应证据而 `success_rate=null`；B 切片单列在 `results/b-pilot/b-slice-summary.json` 与 `results/b-baseline/b-slice-summary.json`。所有 `checks_passed/checks_total` 按现有 checker 的分组检查数计。

## 3. 当前版本逐题结果

### 3.1 有效 pilot

| 题号 | 难度 | 有效 pilot run_id | 状态 | 检查 | 耗时/s | 事件 | 工具调用 |
|---|---|---|---|---:|---:|---:|---:|
| data-001 | medium | 20261221T155206-data-001-cc031ad1 | failed | 2/4 | 11.899 | 28 | 7 |
| data-002 | medium | 20261221T155230-data-002-bcd1ae50 | passed | 4/4 | 14.286 | 31 | 7 |
| data-003 | medium | 20261221T155247-data-003-805cb917 | passed | 3/3 | 15.422 | 27 | 5 |
| data-004 | easy | 20261221T155305-data-004-a7768561 | passed | 3/3 | 14.373 | 34 | 7 |
| data-005 | easy | 20261221T155322-data-005-ec823c40 | passed | 3/3 | 15.033 | 27 | 5 |
| data-006 | hard | 20261225T062607-data-006-5e49a052 | timed_out | 1/3 | 600.224 | 24 | 6 |
| data-007 | hard | 20261225T054848-data-007-09718dd6 | timed_out | 1/3 | 600.239 | 37 | 8 |
| database-001 | medium | 20261221T155416-database-001-5dfc2c35 | passed | 4/4 | 79.867 | 104 | 21 |
| database-002 | hard | 20261225T071538-database-002-c443e7a0 | passed | 4/4 | 435.823 | 128 | 24 |
| database-003 | medium | 20261221T155609-database-003-87a8a644 | passed | 2/2 | 195.905 | 178 | 34 |
| database-004 | medium | 20261221T155928-database-004-13eb3b3b | passed | 3/3 | 106.765 | 133 | 25 |
| database-005 | medium | 20261221T160351-database-005-60bd893b | passed | 4/4 | 97.462 | 125 | 24 |
| database-006 | medium | 20261225T060007-database-006-abd62727 | passed | 4/4 | 107.290 | 55 | 10 |

pilot 耗时均值 176.507 s、中位数 97.462 s、范围 11.899–600.239 s。完整 JSON 见 `results/b-pilot/b-slice-summary.json`。

### 3.2 正式 baseline 与当前参考解

| 题号 | 难度 | 当前参考 run_id | 正式 baseline run_id | 状态 | 检查 | 耗时/s | 事件 | 工具调用 |
|---|---|---|---|---|---:|---:|---:|---:|
| data-001 | medium | 20261221T154838-data-001-4f88d04d | 20261221T160546-data-001-5f830553 | passed | 4/4 | 16.276 | 35 | 9 |
| data-002 | medium | 20261221T154839-data-002-f6c9882d | 20261221T160605-data-002-0d557b2d | passed | 4/4 | 14.515 | 31 | 7 |
| data-003 | medium | 20261221T154840-data-003-b7fa434a | 20261221T160622-data-003-ce35dc8e | passed | 3/3 | 15.923 | 27 | 5 |
| data-004 | easy | 20261221T154841-data-004-41a8e6f5 | 20261221T160640-data-004-43a00221 | passed | 3/3 | 14.992 | 34 | 7 |
| data-005 | easy | 20261221T154841-data-005-5132786b | 20261221T160700-data-005-3692696e | passed | 3/3 | 15.457 | 27 | 5 |
| data-006 | hard | 20261225T064657-data-006-4b3cd998 | 20261225T064908-data-006-1caf3985 | timed_out | 1/3 | 600.187 | 54 | 12 |
| data-007 | hard | 20261225T064705-data-007-b8be73df | 20261225T065910-data-007-8a10f6e5 | timed_out | 3/3 | 600.237 | 50 | 10 |
| database-001 | medium | 20261221T154844-database-001-b23c8fd1 | 20261221T160757-database-001-f94843f8 | passed | 4/4 | 114.731 | 153 | 29 |
| database-002 | hard | 20261225T071534-database-002-b993b048 | 20261225T072256-database-002-e1ea644d | passed | 4/4 | 313.195 | 113 | 21 |
| database-003 | medium | 20261221T154845-database-003-f24aacc4 | 20261221T161023-database-003-daee509b | passed | 2/2 | 131.090 | 133 | 25 |
| database-004 | medium | 20261221T154847-database-004-6899ccd9 | 20261221T161240-database-004-2649b67a | passed | 3/3 | 69.192 | 113 | 21 |
| database-005 | medium | 20261221T160350-database-005-02a5f434 | 20261221T161352-database-005-4e50109d | passed | 4/4 | 65.236 | 128 | 24 |
| database-006 | medium | 20261225T064719-database-006-51180a67 | 20261225T064732-database-006-ba6c85c4 | passed | 4/4 | 91.137 | 55 | 10 |

baseline 耗时均值 158.628 s、中位数 69.192 s、范围 14.515–600.237 s。完整 JSON 见 `results/b-baseline/b-slice-summary.json` 与 `results/b-reference-summary.json`。

## 4. 难度校准、环境与保留证据

1. **难度校准（保留早期版本）**：详见 [verifyflow-b-difficulty.md](verifyflow-b-difficulty.md)。`data-007` 经 11 车/24 单、16/40、17/44 均通过后，扩到 18/48 才使当前 pilot 和 baseline 超出 600 秒；`data-006` 从简单收入题改为 18 服务器/48 负载+反亲和的精确优化后 pilot/baseline 均超时；`database-002` 经 v1→v4 校准，v4 为组合预算+费用+冷却+持有期+方案重建，最终通过但接近预算；`database-006` 经多账户/冻结扣款升级后仍通过，定为 medium。
2. **ACL 环境问题（上一轮已披露）**：前两条 `data-001` pilot `20261221T154901-data-001-fabd104a`、`20261221T155046-data-001-1850b5bd` 有 `SANDBOX_PREPARATION_FAILED`，已归档、从有效统计排除。之后有效运行均用项目内 diagnostic ACL 修复包装（`.runtime/run_agent_with_acl_fix.py`，未提交）在 DSH 启动前修复新 run 的 workspace/run 权限；最终有效 pilot/baseline 的基础设施错误为 0。
3. **保留的旧版本/失败记录**：第一轮的 13 参考、13 有效 pilot、13 baseline 仍在 `evidence/20261221*`；本轮被替换的旧版本 pilot/参考/基线以及所有校准迭代也留在 `runs/` 与 `evidence/20261225*`，其中多数为 `stale_task` 或历史校准材料，不计入当前有效统计。不能删除这些失败来抬高当前通过率。

## 5. 测试、归档与复现

- `python -m bench validate`：30 tasks、0 errors、0 warnings（全组共 50 题尚未创建/ready；这里只验证当前已创建的 30 题）。
- `python -m unittest discover -s tests`：最终代码 `fb41b73` 上重跑 **238 tests in 327.536s，OK**；B 自身 78 项（data 42、database 36）。上一轮及本轮改动的回归断言包含：参考解、合法顺序/格式或独立 SQL/锁定策略变体、按题任务反例、缺失/损坏输出、只读输入保护；本轮难度改题还新增了精确最优反例、反亲和反例、SQL 费用/冷却/预算反例与隐藏夹具。
- 证据归档：`tools/verify_evidence.py` 最终校验 **81 份归档 OK、0 error**。其中 B 新建 64 份（含所有校准/过期记录）；纳入当前有效统计的 B 证据为 **39 份**（13 当前参考 + 13 有效 pilot + 13 baseline）。
- 复现命令（当前工作区）：

```powershell
python -m bench validate
python -m unittest discover -s tests -v
python -m bench report --config experiments/dsh-flash.json --mode pilot --out results/b-pilot
python -m bench report --config experiments/dsh-flash.json --out results/b-baseline
python tools/audit_dsh_runs.py --config experiments/dsh-flash.json --out results/b-audit
python tools/verify_evidence.py
```

- B 的公开模块交付：[contributions/B.md](../../contributions/B.md) 记录实际提交、run_id 与保留的失败；本文件供报告统稿。身份：何云翔 / 241880463 / Git 用户名 Xianyuh。

## 6. 局限（请报告统稿时保留）

- 最终 B 类 baseline 并非全对：11/13 通过、2 题 `timed_out`；其中 `data-006` 没有有效输出，`data-007` 超时时留下了事后可通过的 plan。`database-002` 虽属 hard，但最终 baseline 通过；不能把 3 道 hard 写成“都做不出来”。
- 这些结果只适用于当前配置、当前任务指纹与单次运行；温度/种子为默认，运行间有波动。尤其 `database-002` 曾在上一版本 pilot 超时，属于预算边界题。
- 全组 50 题整体结果仍需汇总所有成员的最终证据；本文件不声称全组总体通过率；B 切片与全组终评分开写。
