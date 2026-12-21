# A：实际贡献记录

姓名/学号：周家超 / 241880377

Git 用户名：Dusty Woods（仓库局部 `user.name`）。按实际工作追加记录，不预填未发生的实验与工时。

## 完成概览

- 完成并冻结 A 负责的 **13/13 题**：`code-001`～`code-007`（7 题）与 `environment-001`～`environment-006`（6 题）；均为 `ready`、`owner=A`、`filesystem_terminal`、600 秒预算。
- 其中 `code-001`、`environment-001` 是对原过于简单 demo 的实质替换，其余 11 题新建；13 题主题、规则、输入输出和操作流程各不相同。
- 为每题提供 `PROMPT.md`、`task.json`、可运行且有真实初始缺陷的 `input/`、`reference/solve.py`、独立 `verify.py`；新增 13 个回归测试文件，共 **129** 个用例，覆盖参考解、独立合法解、反例、损坏输出、只读破坏与超时。
- 全量测试（含原有测试）**160/160 通过**；结构校验 **19 道已创建题、0 错误、0 警告**；A 的 13 个参考解全部通过并归档。
- 在统一配置 `experiments/dsh-flash.json` 下完成真实 DSH 运行：有效 pilot **13/13** 通过，正式 baseline **13/13** 通过；两轮各 **454/454** 个检查组合格，有效运行均无基础设施错误。
- 完成 A 负责的研究问题、相关工作、报告统稿清单、报告源文件、DOCX 与 PDF；报告明确区分可解性、pilot、正式 baseline 与全组 50 题范围。
- 运行材料保存在本机 `runs/`、`results/`、`evidence/`（按仓库规则被 Git 忽略）；**41 份归档**全部通过 `tools/verify_evidence.py`：参考解 13、pilot 15（13 有效 + 2 环境受影响）、baseline 13。

## 贡献记录

| 日期 | 工作内容 | 题号/模块 | Git提交/PR | 实验/自验证据 |
|---|---|---|---|---|
| 2026-12-21 | 登记成员 A 身份与团队信息 | TEAM.md / contributions/A.md | `b5dbc6c` | `TEAM.md` 登记周家超 / 241880377 / Dusty Woods |
| 2026-12-21 | 重建订单结算题：4 模块缺陷、Decimal/零值/阈值/异常边界、88 项检查 | code-001 | `ea945af` | `tests/test_code_001.py` 9/9；参考 `20261221T105712-code-001-c379ce55`；有效 pilot `20261221T110021-code-001-432ad5b5`；baseline `20261221T110354-code-001-5227ea18` |
| 2026-12-21 | 新建半开区间容量、累计占用与幂等预占题；64 项检查 | code-002 | `3b12abf` | `tests/test_code_002.py` 9/9；参考 `20261221T105712-code-002-a2578bc7`；pilot `20261221T110059-code-002-1e866d88`；baseline `20261221T110354-code-002-915b1fee` |
| 2026-12-21 | 新建多规则访问策略判定题：deny 优先、禁用、组、受限通配、条件与输入不变性 | code-003 | `cc16303` | `tests/test_code_003.py` 9/9；参考 `20261221T105713-code-003-74ea44d9`；pilot `20261221T110059-code-003-5437df7b`；baseline `20261221T110354-code-003-5b6f95f7` |
| 2026-12-21 | 新建 Webhook HMAC/时间窗/nonce 状态与常量时间比较题 | code-004 | `ad18da0` | `tests/test_code_004.py` 10/10；参考 `20261221T105714-code-004-2f1868b4`；pilot `20261221T110059-code-004-ef6966b3`；baseline `20261221T110354-code-004-9f84b4de` |
| 2026-12-21 | 新建传递依赖版本求解题：完整校验收、回溯、环、冲突与多解性质验收 | code-005 | `f3c3e28` | `tests/test_code_005.py` 6/6；参考 `20261221T105714-code-005-f7769e0f`；pilot `20261221T110059-code-005-d7fde674`；baseline `20261221T110442-code-005-aba0c18e` |
| 2026-12-21 | 新建事件账本题：幂等去重、乱序重放、连续序号、余额与冲正 | code-006 | `d739cdd` | `tests/test_code_006.py` 6/6；参考 `20261221T105715-code-006-76a827ea`；pilot `20261221T110216-code-006-c3c2dc43`；baseline `20261221T110442-code-006-e32597f3` |
| 2026-12-21 | 新建稳定键集分页题：过滤、多字段方向、自动破平、不透明自包含游标及查询绑定 | code-007 | `15157ee` | `tests/test_code_007.py` 6/6；参考 `20261221T105716-code-007-c5d5b06a`；pilot `20261221T110216-code-007-90059e7f`；baseline `20261221T110442-code-007-51831f93` |
| 2026-12-21 | 实质替换分层配置 demo：defaults→profile→overrides、只读保护与独立语义复核 | environment-001 | `ce0a15b` | `tests/test_environment_001.py` 13/13；参考 `20261221T105718-environment-001-ae12ec7f`；pilot `20261221T110216-environment-001-5f629784`；baseline `20261221T110442-environment-001-1e4f824a` |
| 2026-12-21 | 新建离线插件工具链完整性锁恢复题：批准版本、路径、实时 SHA-256 与契约加载 | environment-002 | `a615076` | `tests/test_environment_002.py` 11/11；参考 `20261221T105718-environment-002-a0e69a00`；pilot `20261221T110216-environment-002-8ece4e90`；baseline `20261221T110611-environment-002-1dd4eb93` |
| 2026-12-21 | 新建中断作业处理器恢复题：读日志、清 stale lock/tmp/孤立结果、改运行状态并真实重放 | environment-003 | `451878d` | `tests/test_environment_003.py` 16/16；参考 `20261221T105719-environment-003-e65285f3`；pilot `20261221T110326-environment-003-2dfde171`；baseline `20261221T110611-environment-003-9e8ddc9d` |
| 2026-12-21 | 新建可复现构建恢复题：修配置、清旧 dist、真实重建并独立重算字节/哈希；补跟踪被 `.gitignore` 的初始 dist 夹具 | environment-004 | `bd6b8c7`、`aa57b54` | `tests/test_environment_004.py` 10/10；参考 `20261221T105720-environment-004-ca6f3a70`；pilot `20261221T110326-environment-004-fdbe352d`；baseline `20261221T110612-environment-004-37fc2ea6` |
| 2026-12-21 | 新建本地 loopback 指标服务配置恢复题：绑定、路由、数据、只读拒绝、健康与审计 | environment-005 | `ecbe539` | `tests/test_environment_005.py` 13/13；参考 `20261221T105721-environment-005-23cfb951`；pilot `20261221T110326-environment-005-2a7236ca`；baseline `20261221T110612-environment-005-5d59f062` |
| 2026-12-21 | 新建中断发布快照回滚题：读 runbook/journal、恢复 last_stable、清锁与 staging、保留损坏证据 | environment-006 | `4f9062b` | `tests/test_environment_006.py` 11/11；参考 `20261221T105723-environment-006-46103939`；pilot `20261221T110326-environment-006-3a7d15fc`；baseline `20261221T110631-environment-006-accbb27c` |
| 2026-12-21 | 真实实验的环境排查：发现两条 code-001 pilot 受 `SANDBOX_PREPARATION_FAILED` 影响，保留并归档原记录，设置项目内 Node 可写 TEMP/TMP 后全量复测，完成 pilot、baseline 与环境审计 | 实验基础设施 / 全部 A 题 | 题面未变；生效提交 `15157ee` | 受影响尝试 `20261221T105731-code-001-79fb5716`、`20261221T105858-code-001-3cebca0b` 已归档但不计入有效结果；`results/a-audit/environment_audit.json` 对最新有效 pilot 报 `environment_affected_count=0`；`results/a-baseline/summary.json` 仅 A 切片 13/13，全量 `success_rate=null` |
| 2026-12-21 | 完成研究问题、相关工作、基准方法、实验设置、A 类结果分析、4 个真实轨迹案例、局限、参考文献与复现附录；出具全组报告统稿清单 | 公共模块：研究问题、相关工作、报告统稿 | `a1ea1ea` | `docs/report/verifyflow-a-report.md`、`.docx`、15 页 `.pdf`；`docs/report/editorial-checklist.md`；真实轨迹案例取自有效 pilot `432ad5b5`、`d7fde674`、`2dfde171`、`3a7d15fc` |

## 自验与实验口径说明

- 参考解通过（13/13）只说明可解性，不是模型基线；`bench reference --all` 未用于替代单题运行。
- 正式 baseline 为冻结版本下每题一次、无 `--pilot` 的真实运行。A 切片通过率 13/13；`bench report` 的总体 `success_rate` 因其他成员题目未运行而为 `null`，不应写成全组 50 题通过率。
- 26 次最终有效运行（13 次 pilot + 13 次 baseline）：全部 `checker_status=ok`、`checker_success=true`、退出码 0、未超时、轨迹格式有效、无基础设施错误。两轮各 454 个检查组全部通过。
- 两次环境受影响尝试的验收虽为 88/88，但轨迹含 `SANDBOX_PREPARATION_FAILED`，已如实保留归档并排除；四条同批被中止的未完成 pilot 记录保留在本机 `runs/`，不计入任何结果或归档校验数。
- 全部提交已推送至 `origin/work/member-a`；本机无 GitHub CLI，未创建/合并 Pull Request。报告统稿全组终稿仍需其他成员按 `docs/report/editorial-checklist.md` 提交其题目、真实证据和贡献后合并。
