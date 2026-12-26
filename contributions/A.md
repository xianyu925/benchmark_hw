# A：实际贡献记录

姓名/学号：周家超 / 241880377

Git 用户名：Dusty Woods（仓库局部 `user.name`）。按实际工作追加记录，不预填未发生的实验与工时。

## 最终完成概览

- 完成并冻结 A 负责的 **13/13 题**：`code-001`～`code-007`（7 题）与 `environment-001`～`environment-006`（6 题）；均为 `ready`、`owner=A`、`filesystem_terminal`、600 秒预算。
- 首版 13 题均已完成；2026-12-25 对 `code-005/006/007` 实施多轮语义升级，2026-12-26 对 **全部 13 题**完成难度优化与难度分层：`code-001/003/004/006` 增加跨模块/策略/签名/账本约束与规模契约，`code-002` 增加带冲突多方案收益规划，`code-007` 升级为双向快照游标、谓词与冻结直方图，6 道 environment 题加入更深恢复陷阱与配置契约。
- 为每题提供 `PROMPT.md`、`task.json`、真实缺陷的 `input/`、`reference/solve.py`、独立 `verify.py`；A 的 13 个回归测试文件共 **203** 个 unittest，仓库全量 **234/234 通过**；结构校验 19 道已创建题、0 错误、0 警告。
- 最终真实 DSH/DeepSeek Flash 结果：参考解 **13/13** 通过；pilot **11 通过 + 2 超时**；正式 baseline **11 通过 + 2 超时**。未通过题为 `code-002` 与 `code-005`（四次均 `exit_code=124,timed_out=true`，耗时约 600.1–600.2 秒）；终止时二者工作区 checker 分别已 200/200 与 165/165 全通过，但按框架成功定义（需正常退出且未超时）仍计 `timed_out` 而非成功。
- 最终正式 A 切片：code **5/7** 通过（2 超时）、environment **6/6** 通过，合计 **11/13（84.62%）**，落在 2–3 题未通过的目标区间。`bench report` 汇总为 `passed=11,timed_out=2,not_run=6`，总体 `success_rate=null`（其他成员题未完成，不冒充全组 50 题）。
- 分层结果：environment 6 题约 8–14 秒；code-003/006/001/004 约 48–99 秒；code-007 长任务 417.2 秒（pilot）/385.0 秒（baseline）通过 400 项检查；`code-002`、`code-005` 均在 600 秒预算处超时但功能产物通过全部隐藏检查。
- 最终有效运行均无基础设施错误、无环境受影响；`evidence/` 共 **100** 份归档全部通过 SHA-256 校验，含各轮难度版本的历史运行（最终统计只取各题最新指纹）。

## 贡献记录

| 日期 | 工作内容 | 题号/模块 | Git提交/PR | 实验/自验证据 |
|---|---|---|---|---|
| 2026-12-21 | 登记成员 A 身份与团队信息 | TEAM.md / contributions/A.md | `b5dbc6c` | TEAM 登记周家超 / 241880377 / Dusty Woods |
| 2026-12-21 | 重建订单结算题：4 模块缺陷、零值/默认/舍入/阈值/异常边界 | code-001 | `ea945af` | 初版 88 项检查；pilot `20261221T110021-code-001-432ad5b5`；baseline `20261221T110354-code-001-5227ea18` |
| 2026-12-21 | 半开区间容量、累计占用与幂等预占题 | code-002 | `3b12abf` | 初版 64 项检查；pilot `20261221T110059-code-002-1e866d88`；baseline `20261221T110354-code-002-915b1fee` |
| 2026-12-21 | 多规则访问策略：deny 优先、禁用、主体组、受限通配、条件与输入不变性 | code-003 | `cc16303` | 初版 10 项检查；pilot `20261221T110059-code-003-5437df7b`；baseline `20261221T110354-code-003-5b6f95f7` |
| 2026-12-21 | Webhook HMAC/时间窗/nonce 状态与常量时间比较题 | code-004 | `ad18da0` | 初版 10 项检查；pilot `20261221T110059-code-004-ef6966b3`；baseline `20261221T110354-code-004-9f84b4de` |
| 2026-12-21 | 初版传递依赖求解题并纳入初始基线 | code-005 v1 | `f3c3e28` | 初版 pilot `20261221T110059-code-005-d7fde674` / baseline `20261221T110442-code-005-aba0c18e` 通过；升级后旧指纹失效 |
| 2026-12-21 | 初版事件账本题并纳入初始基线 | code-006 v1 | `d739cdd` | 初版 pilot `20261221T110216-code-006-c3c2dc43` / baseline `20261221T110442-code-006-e32597f3` 通过；升级后旧指纹失效 |
| 2026-12-21 | 初版稳定键集分页题并纳入初始基线 | code-007 v1 | `15157ee` | 初版 pilot `20261221T110216-code-007-90059e7f` / baseline `20261221T110442-code-007-51831f93` 通过；升级后旧指纹失效 |
| 2026-12-21 | 实质替换分层配置 demo、只读保护与独立语义复核 | environment-001 | `ce0a15b` | 初版测试 13/13；pilot `20261221T110216-environment-001-5f629784`；baseline `20261221T110442-environment-001-1e4f824a` |
| 2026-12-21 | 离线插件完整性锁恢复题：批准版本、路径、实时 SHA-256、契约加载 | environment-002 | `a615076` | 初版测试 11/11；pilot `20261221T110216-environment-002-8ece4e90`；baseline `20261221T110611-environment-002-1dd4eb93` |
| 2026-12-21 | 中断作业处理器恢复题：读日志、清锁/临时检查点/孤立结果、可信重放 | environment-003 | `451878d` | 初版测试 16/16；pilot `20261221T110326-environment-003-2dfde171`；baseline `20261221T110611-environment-003-9e8ddc9d` |
| 2026-12-21 | 可复现构建恢复题并强制跟踪被 `.gitignore` 的初始 dist 夹具 | environment-004 | `bd6b8c7`、`aa57b54` | 初版测试 10/10；pilot `20261221T110326-environment-004-fdbe352d`；baseline `20261221T110612-environment-004-37fc2ea6` |
| 2026-12-21 | 本地 loopback 指标服务配置恢复题：绑定、路由、数据、只读拒绝、健康/审计 | environment-005 | `ecbe539` | 初版测试 13/13；pilot `20261221T110326-environment-005-2a7236ca`；baseline `20261221T110612-environment-005-5d59f062` |
| 2026-12-21 | 中断发布快照回滚题：读 runbook/journal、恢复指针、清锁/staging、保留历史 | environment-006 | `4f9062b` | 初版测试 11/11；pilot `20261221T110326-environment-006-3a7d15fc`；baseline `20261221T110631-environment-006-accbb27c` |
| 2026-12-25 | 难度 v2–v6：code-005 加 conflicts/feature/alternatives/规范化最优与大规模性能契约；code-006 加 hold/capture/release 状态机；code-007 改快照一致自包含游标 | code-005/006/007 | `8d8688d`、`bc2a78a`、`e1e34c8`、`ffc9f30`、`213bda9`、`c210b50`、`ca4e44f`、`24c4e82` | 多轮 pilot 全通过；旧版本运行保留为历史 |
| 2026-12-25 | code-005 最终版：保留语义/规模/8 秒验收，移除隐藏大用例具体构造剧透 | code-005 | `5498f7e` | 参考 `20261225T134349-code-005-b51947cc`；**pilot `20261225T134355-code-005-12ec13eb` 600.125s、exit124、timed_out（checker 165/165）**；**baseline `20261225T135403-code-005-b271d2f3` 600.094s、exit124、timed_out（checker 165/165）** |
| 2026-12-26 | 难度优化第一批：code-001 加 coupon 折扣后单次 HALF_UP；code-002 改峰值并发容量；code-003 加 group_parents 传递闭包、lt/gt/not_in 条件与 14 个公开样例；code-004 加多密钥轮换、多段 X-Signature 与大缓存 nonce 清理规模契约 | code-001～004 | `07455e5` | 测试分别 15/13/15/17 项；pilot/baseline 均通过（最终运行见下） |
| 2026-12-26 | 难度优化第一批：6 道 environment 题加深恢复陷阱——001 损坏 release profile；002 引入与受保护 runtime 不兼容的诱饵批准版本；003 增加 job-005 与嵌套过期残留；004 更深的旧构建残留与需删除的 legacy_compat；005 可编辑分页/体积上限与 413；006 增加 build-120 中断证据与嵌套锁 | environment-001～006 | `b2c3cce` | 测试分别 18/14/18/12/13/12 项；pilot/baseline 均通过（最终运行见下） |
| 2026-12-26 | code-006 加 hold `extend` 事件、截止时间堆与 40,001 事件规模场景 | code-006 | `c2ce64f` | 测试 16 项；参考 `20261226T044427-code-006-59874d00`；pilot `20261226T044010-code-006-ae18a17e`(47.766s/360)；baseline `20261226T044059-code-006-eca6d61c`(52.609s/360) |
| 2026-12-26 | code-007 v4：双向 prev/next 游标、total/页面元数据、status_in 过滤与 15 秒大规模场景 | code-007 | `157c9e7` | v4 中间版本 pilot `20261226T033726-code-007-9aeea2d3`(290.0s/248) 通过；随后被 v5 取代，旧运行留作历史 |
| 2026-12-26 | code-002 新增带冲突多方案收益规划 `plan`：峰值容量、冲突图、精确最优、约 30 候选/4 方案/8 秒契约与独立 oracle/对抗大用例；保留 `reserve` 全部语义 | code-002 | `5417107` | 测试 17 项；参考 `20261226T044423-code-002-8ab81997`；**pilot `20261226T035829-code-002-b9d67115` 600.172s、exit124、timed_out（checker 200/200）**；**baseline `20261226T040900-code-002-d8d9a775` 600.172s、exit124、timed_out（checker 200/200）** |
| 2026-12-26 | code-007 v5：新增布尔谓词 `where` 与规范化绑定、冻结 `facets` 直方图、移除优化实现提示、加强约 9600 行/240 页含合法行变更的大场景 | code-007 | `2188d0a` | 测试 21 项；参考 `20261226T044429-code-007-15e39119`（约 10.0s）；pilot `20261226T041943-code-007-7bbb9ebf`(417.188s/400)；baseline `20261226T042708-code-007-92efcb40`(384.969s/400) |
| 2026-12-26 | 最终冻结版本统一复测：9 道升级题与 13 道参考解重新生成/归档；全量 234 测试、19 题结构校验、证据校验与报告/审计汇总 | 公共验证与报告 | 见最终文档提交 | 9 道题最终 pilot/baseline 全部通过（见报告附录 B）；`results/a-pilot/summary.json` 与 `results/a-baseline/summary.json` 均 `passed=11,timed_out=2,not_run=6`；`results/a-audit/environment_audit.json` 环境受影响 0；100 份归档通过 `tools/verify_evidence.py` |

## 口径与注意

- **最终结果不是 13/13，也不是单题失败**。当前题面/验收器/指纹下，`code-002` 与 `code-005` 在 pilot 和 baseline 中均于 600 秒预算处被终止；任何更早通过的版本都已被题目升级变成过期历史，不能替代超时结果。两题终止时工作区 checker 分别通过 200/200 与 165/165，这是重要的分层事实，但框架的成功定义还要求进程正常结束（`exit_code=0`、`timed_out=false`），故正式状态为 `timed_out`。
- 最终有效运行 26 次（13 pilot + 13 baseline）：22 次成功、4 次超时（2 题各 2 次）；最终各题最新运行环境审计无 `SANDBOX_PREPARATION_FAILED`、无未完成轨迹；早先 code-001 两条环境受影响尝试（`20261221T105731-code-001-79fb5716`、`20261221T105858-code-001-3cebca0b`）及四条被中止 pilot 保留为历史，不计最终成功/失败分母。
- 归档从 63 份增加到 **100** 份：新增最终参考解 13 份、最终 pilot/baseline 26 份中的 24 份新归档（`code-005` 两条最终运行原有归档复用）；全部仅本机保留并哈希校验；最终统计只采用当前指纹的最新运行。
- 最终提交将推送至 `origin/work/member-a-difficulty`，随后合并到 `work/member-a` 并删除远程 `work/member-a-difficulty`；最终验证通过后并入 `main`。全组 50 题最终报告仍需其他成员按 `docs/report/editorial-checklist.md` 补齐后合并。
