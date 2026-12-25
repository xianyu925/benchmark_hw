# A：实际贡献记录

姓名/学号：周家超 / 241880377

Git 用户名：Dusty Woods（仓库局部 `user.name`）。按实际工作追加记录，不预填未发生的实验与工时。

## 最终完成概览

- 完成并冻结 A 负责的 **13/13 题**：`code-001`～`code-007`（7 题）与 `environment-001`～`environment-006`（6 题）；均为 `ready`、`owner=A`、`filesystem_terminal`、600 秒预算。
- 其中 `code-001`、`environment-001` 实质替换原 demo，其余 11 题新建；后续对 `code-005/006/007` 做了多轮**语义级难度强化**。
- 为每题提供 `PROMPT.md`、`task.json`、真实缺陷的 `input/`、`reference/solve.py`、独立 `verify.py`；A 的 13 个回归测试文件共 **151** 个 unittest，当前全量 **182/182 通过**；结构校验 19 道已创建题、0 错误、0 警告。
- 最终真实 DSH/DeepSeek Flash 结果：参考解 **13/13** 通过；pilot **12 通过 + 1 超时**；正式 baseline **12 通过 + 1 超时**。未通过题为 `code-005`（两次均 `exit_code=124,timed_out=true`，耗时约 600.1 秒）；终止时其工作区 checker 已 165/165，通过框架规则仍计 `timed_out` 而非成功。
- 最终正式 A 切片：code **6/7** 通过、environment **6/6** 通过，合计 **12/13（92.31%）**。`bench report` 汇总为 `passed=12,timed_out=1,not_run=6`，总体 `success_rate=null`（其他成员题未完成，不冒充全组 50 题）。
- 最终有效运行均无基础设施错误、无环境受影响；`evidence/` 共 **63** 份归档全部通过 SHA-256 校验，含旧难度版本的历史运行（最终统计只取各题最新指纹）。

## 贡献记录

| 日期 | 工作内容 | 题号/模块 | Git提交/PR | 实验/自验证据 |
|---|---|---|---|---|
| 2026-12-21 | 登记成员 A 身份与团队信息 | TEAM.md / contributions/A.md | `b5dbc6c` | TEAM 登记周家超 / 241880377 / Dusty Woods |
| 2026-12-21 | 重建订单结算题：4 模块缺陷、零值/默认/舍入/阈值/异常边界、88 项检查 | code-001 | `ea945af` | `tests/test_code_001.py` 9/9；参考 `20261221T105712-code-001-c379ce55`；pilot `20261221T110021-code-001-432ad5b5`；baseline `20261221T110354-code-001-5227ea18` |
| 2026-12-21 | 半开区间容量、累计占用与幂等预占题；64 项检查 | code-002 | `3b12abf` | `tests/test_code_002.py` 9/9；参考 `20261221T105712-code-002-a2578bc7`；pilot `20261221T110059-code-002-1e866d88`；baseline `20261221T110354-code-002-915b1fee` |
| 2026-12-21 | 多规则访问策略：deny 优先、禁用、主体组、受限通配、条件与输入不变性 | code-003 | `cc16303` | `tests/test_code_003.py` 9/9；参考 `20261221T105713-code-003-74ea44d9`；pilot `20261221T110059-code-003-5437df7b`；baseline `20261221T110354-code-003-5b6f95f7` |
| 2026-12-21 | Webhook HMAC/时间窗/nonce 状态与常量时间比较题 | code-004 | `ad18da0` | `tests/test_code_004.py` 10/10；参考 `20261221T105714-code-004-2f1868b4`；pilot `20261221T110059-code-004-ef6966b3`；baseline `20261221T110354-code-004-9f84b4de` |
| 2026-12-21 | 初版传递依赖求解题并纳入初始基线 | code-005 v1 | `f3c3e28` | 初版 pilot `20261221T110059-code-005-d7fde674` / baseline `20261221T110442-code-005-aba0c18e` 通过；升级后旧指纹失效 |
| 2026-12-21 | 初版事件账本题并纳入初始基线 | code-006 v1 | `d739cdd` | 初版 pilot `20261221T110216-code-006-c3c2dc43` / baseline `20261221T110442-code-006-e32597f3` 通过；升级后旧指纹失效 |
| 2026-12-21 | 初版稳定键集分页题并纳入初始基线 | code-007 v1 | `15157ee` | 初版 pilot `20261221T110216-code-007-90059e7f` / baseline `20261221T110442-code-007-51831f93` 通过；升级后旧指纹失效 |
| 2026-12-21 | 实质替换分层配置 demo、只读保护与独立语义复核 | environment-001 | `ce0a15b` | 测试 13/13；参考 `20261221T105718-environment-001-ae12ec7f`；pilot `20261221T110216-environment-001-5f629784`；baseline `20261221T110442-environment-001-1e4f824a` |
| 2026-12-21 | 离线插件完整性锁恢复题：批准版本、路径、实时 SHA-256、契约加载 | environment-002 | `a615076` | 测试 11/11；参考 `20261221T105718-environment-002-a0e69a00`；pilot `20261221T110216-environment-002-8ece4e90`；baseline `20261221T110611-environment-002-1dd4eb93` |
| 2026-12-21 | 中断作业处理器恢复题：读日志、清锁/临时检查点/孤立结果、可信重放 | environment-003 | `451878d` | 测试 16/16；参考 `20261221T105719-environment-003-e65285f3`；pilot `20261221T110326-environment-003-2dfde171`；baseline `20261221T110611-environment-003-9e8ddc9d` |
| 2026-12-21 | 可复现构建恢复题并强制跟踪被 `.gitignore` 的初始 dist 夹具 | environment-004 | `bd6b8c7`、`aa57b54` | 测试 10/10；参考 `20261221T105720-environment-004-ca6f3a70`；pilot `20261221T110326-environment-004-fdbe352d`；baseline `20261221T110612-environment-004-37fc2ea6` |
| 2026-12-21 | 本地 loopback 指标服务配置恢复题：绑定、路由、数据、只读拒绝、健康/审计 | environment-005 | `ecbe539` | 测试 13/13；参考 `20261221T105721-environment-005-23cfb951`；pilot `20261221T110326-environment-005-2a7236ca`；baseline `20261221T110612-environment-005-5d59f062` |
| 2026-12-21 | 中断发布快照回滚题：读 runbook/journal、恢复指针、清锁/staging、保留历史 | environment-006 | `4f9062b` | 测试 11/11；参考 `20261221T105723-environment-006-46103939`；pilot `20261221T110326-environment-006-3a7d15fc`；baseline `20261221T110631-environment-006-accbb27c` |
| 2026-12-25 | 难度 v2：code-005 加 conflicts 与唯一规范化最优；code-006 加 hold/capture/release 状态机；code-007 改快照一致自包含游标 | code-005/006/007 | `8d8688d`、`bc2a78a`、`e1e34c8` | 新版本 pilot 均通过：code-005 `20261225T120623-code-005-4a217aa3`(161.0s/83)；code-006 `20261225T120623-code-006-724c5b27`(29.0s/249)；code-007 `20261225T120623-code-007-0b4d3664`(82.7s/162) |
| 2026-12-25 | 难度 v3：code-005 加 feature 激活/并集/循环；code-006 加逻辑时间与 hold 自动到期 | code-005/006 | `ffc9f30`、`213bda9` | pilot：code-005 `20261225T121626-code-005-7f808ba9`(211.2s/126通过)；code-006 `20261225T121626-code-006-eda04651`(37.2s/320通过) |
| 2026-12-25 | 难度 v4：code-005 加 alternatives 的 OR 组/组间 AND/所有满足选项边与闭包 | code-005 | `c210b50` | 新 reference/独立 oracle 通过；pilot `20261225T123014-code-005-7a20044d`(221.4s/158通过)；旧版运行留作历史 |
| 2026-12-25 | 难度 v5：code-005 公开规模/8秒性能契约并加入 20–24 包大用例、参考改可扩展传播/记忆化搜索 | code-005 | `ca4e44f` | 参考/测试15项；pilot `20261225T124045-code-005-9d4031dd`(396.4s/162通过)；baseline `20261225T124728-code-005-0f3b9b8c`(439.1s/162通过) |
| 2026-12-25 | 难度 v6：新增 feature 互斥对称可选诱饵对抗大用例并公开提示；随后发现提示过具体会使模型专门优化 | code-005 | `24c4e82` | 含提示版本 pilot `20261225T133202-code-005-398dfce4`(399.5s通过)、baseline `20261225T133852-code-005-c3d16857`(259.5s通过)，仅作历史 |
| 2026-12-25 | 最终版：保留相同语义/规模/性能验收，移除隐藏大用例的具体构造剧透，并验证最终冻结版本 | code-005 | `5498f7e` | 参考 `20261225T134349-code-005-b51947cc` 通过；**pilot `20261225T134355-code-005-12ec13eb` 600.125s、exit124、timed_out（工作区checker 165/165）**；**baseline `20261225T135403-code-005-b271d2f3` 600.094s、exit124、timed_out（checker 165/165）** |
| 2026-12-25 | code-006 最终（v3）真实复测并归档；code-007 最终（v2）真实复测并归档 | code-006/007 | 最终代码 `213bda9` / `e1e34c8` | 参考 code-006 `20261225T121622-code-006-cb2e4938`、code-007 `20261225T120617-code-007-c93033c9`；code-006 pilot `20261225T121626-code-006-eda04651`(37.2s) / baseline `20261225T131400-code-006-5b282f73`(28.45s) 通过；code-007 pilot `20261225T120623-code-007-0b4d3664`(82.7s) / baseline `20261225T131400-code-007-f4085d62`(107.3s) 通过 |
| 2026-12-25 | 更新研究问题/相关工作/难度迭代与最终结果分析，重生成 12 页 PDF 与统稿清单；最终全量测试 182/182、19题结构 0 错、63归档校验通过 | 公共模块：研究问题、相关工作、报告统稿 | 见本文件所在文档提交 | 报告 [verifyflow-a-report.pdf](verifyflow-a-report.pdf)、`editorial-checklist.md`；`results/a-pilot/summary.json`、`results/a-baseline/summary.json` 均 passed12/timed_out1/not_run6；归档 `evidence/**` |

## 口径与注意

- **最终结果不是 13/13**。当前题面/验收器/指纹下，`code-005` 两次都在 600 秒预算处被终止；任何更早通过的 code-005 版本都已被题目升级变成过期历史，不能替代当前超时结果。该题的产物已通过 checker 是重要的分层事实，但框架的成功定义还要求进程正常结束，故正式状态为 `timed_out`。
- 最终有效运行 26 次（13 pilot + 13 baseline）：25 次成功、1 题两次超时；最终各题最新运行环境审计无 `SANDBOX_PREPARATION_FAILED`、无未完成轨迹；早先 code-001 两条环境受影响尝试（`20261221T105731-code-001-79fb5716`、`20261221T105858-code-001-3cebca0b`）及四条被中止 pilot 保留为历史，不计最终成功/失败分母。
- 归档从初版 41 份增加到 **63** 份：参考解 22、pilot 23、baseline 18。多出的为各轮题目升级/已标记过期或被替代的试验，全部仅本机保留并哈希校验；最终统计只采用当前指纹的最新运行。
- 最终提交已推送至 `origin/work/member-a-difficulty` 并快进 `main`；无 GitHub CLI，未另行创建 PR。全组 50 题最终报告仍需其他成员按 `docs/report/editorial-checklist.md` 补齐后合并。
