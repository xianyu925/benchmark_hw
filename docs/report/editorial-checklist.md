# VerifyFlow-50 报告统稿清单（成员 A 维护）

本清单用于把 B、C、D 的最终结果并入 [成员 A 提交稿](verifyflow-a-report.md) 或团队主稿。统稿只接受可核对的题面、验收结果、原始轨迹和归档，不预填、不推测未运行的数据。

## 1. 当前合并状态

| 成员 | 负责类别 | 当前可见题目 | 可并入本文的真实模型结果 | 状态 |
|---|---|---:|---|---|
| A | code / environment | 13/13 ready | 最终 pilot 11 通过 + 2 超时、baseline 11 通过 + 2 超时（`code-002`、`code-005`）；参考解 13/13；含多轮难度版本与 2 条环境受影响历史 | 已完成本稿并归档 |
| B | data / database | 2 道原始 demo | 未提供 | 等 B 提交 |
| C | documents / planning | 2 道原始 demo | 未提供 | 等 C 提交；C 同时维护共享评测配置 |
| D | browser / api | 2 道原始 demo | 未提供 | 等 D 提交 |

因此当前不能生成“全组 50 题总体成功率”。`results/a-baseline/summary.json` 中 `success_rate=null`，A 的 code 为 5 passed + 2 timed_out，environment 为 6 passed；正式汇总为 passed=11、timed_out=2、not_run=6。其他类别保持未运行/待补齐，不得手改为全组总体结论。

## 2. 各成员提交统稿的最小材料

1. `docs/task_plan.csv` 中归属自己的全部题号对应目录，且 `task.json.status="ready"`；替换 demo 的题目要说明实质改动。
2. 每题四件套：`PROMPT.md`、非空 `input/`、`reference/solve.py`、`verify.py`；新增题目测试文件。
3. 全量测试与结构校验的最终命令、退出码和日期；参考解 run_id 与归档路径。
4. 每题真实 Agent 证据：有效 pilot 与正式 baseline 的 run_id、模型配置、退出码、是否超时、checker 状态、环境审计状态。失败、环境异常、题目修订与复测都要保留，不能只交成功样本。
5. 最终报告所需数据：准确题名、能力标签、最终检查项数与通过情况、耗时、工具调用/事件数、至少一个可追溯的案例轨迹。
6. 更新 `contributions/B.md`、`C.md` 或 `D.md`，记录实际工作、命令、run_id、发现的问题和复测，不虚报工时或模型成绩。

## 3. 统稿前必须执行的复核

```powershell
# 在最终冻结提交上执行；若团队仍使用本列表环境，可先激活对应 Python
python -m bench validate
python -m unittest discover -s tests -v
python -m bench report --config experiments/dsh-flash.json --mode pilot --out results/final-pilot
python -m bench report --config experiments/dsh-flash.json --out results/final-baseline
python tools/audit_dsh_runs.py --config experiments/dsh-flash.json --out results/final-audit
python tools/verify_evidence.py
```

检查要点：

- 报告中的题目数量、负责人、状态与 `docs/task_plan.csv`、各 `task.json` 一致；终稿目标为恰好 50 题、所有题目 ready、8 类配额为 7/6/7/6/6/6/6/6。
- 配置、框架、依赖、题目版本发生任何改变，旧运行只作为历史记录；报告只使用与当前指纹一致的运行或明确标注为过期。
- 将 `bench report` 的 `passed`、`failed`、`timed_out`、`agent_error` 与 `environment_audit` 的 `environment_affected` 分开；不能把 `checker_success=true` 直接当作有效模型成功率。当前 `code-002`（200/200）与 `code-005`（165/165）的退出码 124/timed_out=true、checker_success=true 正是必须按超时计失败的案例；审计的 goal_acceptance_count=13 只是工作区目标检查口径。
- 对每个报告的案例确认 `trace/dsh.raw.jsonl` 与 `trace/agent.jsonl` 存在、非空、结构合法；案例叙述只引用可观察的工具调用、文件变化和验收结果。
- 把 models 实际版本写为配置记录版本；若服务端更新导致标识映射变化，按当次记录注明，不把旧名当作确定模型。
- 最终报告至少含摘要、引言、相关工作、构建方法、实验设置、结果与分析、局限、结论、参考文献、附录；至少三个有真实轨迹的案例；导出 PDF 并核对分页、表格与中文字体。

## 4. 建议的合并顺序

1. 先合并 A 完成稿的通用方法、研究问题、相关工作与 A 类结果，保留本清单的范围说明。
2. 汇总 B、C、D 的题目矩阵与能力覆盖；把各类别最终报告中的计数与 A 的切片、框架全量输出交叉核对。
3. 从全体有效轨迹中选至少 3 个不同能力类别的代表案例；若包含失败，需先排除环境故障与验收器缺陷，再分析模型策略。
4. 生成全组 `summary.json` 与 `environment_audit.json`；只有 50 题都具备匹配配置、当前指纹和有效证据时，才填写总体通过率。
5. 更新统一贡献表与 Git 提交号；将 PDF、报告源文件、完整证据和忽略目录中的必要实验材料一起装入最终课程作业包（按组号命名），不要只交 `git archive`。

## 5. 当前 A 稿可复用的证据入口

- 最终正式基线：`results/a-baseline/baseline.csv`、`results/a-baseline/summary.json`（passed=11、timed_out=2、not_run=6）
- 最终 pilot 汇总：`results/a-pilot/summary.json`（同为 passed=11、timed_out=2、not_run=6）
- 最终 pilot 的环境审计：`results/a-audit/environment_audit.json`（environment_affected_count=0；goal_acceptance_count=13 不等同于正式成功）
- 证据归档：`evidence/<run_id>/`，共 100 份（含各难度版本与被替代的历史），归档内的 SHA-256 清单与 `run.json` 可逐项核对；最终统计只取各题当前指纹的最新运行
- A 贡献记录：`contributions/A.md`
