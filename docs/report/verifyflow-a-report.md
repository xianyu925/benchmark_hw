# VerifyFlow-50 课程项目报告（成员 A 提交稿）

**研究主题：多约束工作流中 Agent 的可靠执行与结果验证**

> 稿件范围说明：本稿由成员 A（周家超，241880377）撰写，包含研究问题、相关工作、A 负责的 13 道 code/environment 题、多轮真实实验与难度优化记录，以及供全组统稿使用的口径。当前工作区没有 B、C、D 成员完成的其余 37 题及真实实验，因此本文不虚构全组 50 题总体通过率。最终组稿时应按 `editorial-checklist.md` 并入其余成员数据。

## 摘要

工具型大语言模型正在从“给出答案”转向“在真实环境中完成工作”。这类工作的成败不仅取决于最终产物，还取决于多约束是否同时满足、只读资源是否被保留、实验是否在预算内结束，以及失败来自模型策略还是运行环境。VerifyFlow-50 要求每道题同时给出题面、输入、参考解、独立验收器和真实 Agent 证据。

本文完成成员 A 负责的 13 道题，并针对首轮 13/13 全部通过、区分度不足的问题进行了多轮**语义级难度优化**。2026-12-25 围绕传递依赖求解、事件账本与快照分页连续升级 `code-005/006/007`；2026-12-26 进一步对全部 13 题做难度分层：为订单结算、访问策略、Webhook 签名和账本增加新的类型/边界/规模约束，把 `code-002` 从简单容量预占升级为“幂等预占 + 带冲突多方案收益规划”，把 `code-007` 升级为双向游标、布尔谓词、冻结直方图与大规模全量校验，并为 6 道 environment 题增加更深的恢复陷阱与配置契约。最终冻结版本的统一 DSH/DeepSeek Flash 实验结果为：参考解 13/13 通过；pilot 与正式 baseline 均为 **11/13 成功、2/13 超时**（`code-002` 与 `code-005`）。两题共四次超时运行留下的工作区分别已通过 200/200 与 165/165 项隐藏检查，但 Agent 在 600 秒预算内没有完成并正常退出，因此按框架定义仍是不成功。`code-007` 在 417.2 秒（pilot）/385.0 秒（baseline）内通过 400 项检查，形成紧邻超时区的困难但可解层；environment 6 题约 8–14 秒通过。最终 A 切片为 11/13（84.62%），恰好落在 2–3 题未通过的目标区间，并呈现清晰的难度梯度。

## 1 研究问题

### 1.1 背景与研究动机

工具型 Agent 把语言模型推理与外部动作连接起来。ReAct 将推理与动作交错，使模型能依据环境反馈更新计划；Toolformer 探索模型自主学习何时调用工具；Gorilla 面向大规模真实 API 研究调用生成。[1–3] 评测重点随之从回答相似度转向任务能否在真实环境中完成。

真实工作流通常同时要求目标正确、多个约束兼容、只读资源不变、异常被安全处理、结果可复现，并受时间与工具预算限制。单看最终文本或一个功能断言，会把“碰巧产出正确答案却没有完成验证流程”“依赖环境故障才失败”“超出预算”混为一谈。因此需要可运行、可独立验收、可审计轨迹的题目单元。

### 1.2 研究问题

- **RQ1 任务完成**：Agent 能否在固定工具与预算下，把题面要求落实为工作区中的正确产物并正常退出？
- **RQ2 约束与验证**：满足主要目标时，是否同时守住数值边界、安全语义、幂等、状态恢复、可复现性与只读保护？
- **RQ3 失败归因与难度区分**：失败来自题目/验收器、运行环境，还是模型在搜索、状态管理或预算控制上的不足？题目能否形成有意义的难度梯队？

### 1.3 本文贡献

1. 完成 7 道 code 题与 6 道 environment 题，全部 `ready`；每题有可执行参考解、独立验收器与回归测试。
2. 针对首轮全部通过的问题，实施多轮可复核的难度迭代并完成全部 13 题的难度分层。最终 13 题中 11 题通过，`code-002` 与 `code-005` 在 pilot 与正式 baseline 中均于 600 秒超时，达到 2–3 道未通过的目标区间。
3. 保留每次通过、失败、环境异常及修订原记录，使用指纹使旧版本运行失效，不挑选旧版本的高分替代当前版本。最终保留 100 份可校验归档（含各轮历史版本），最终统计只采用当前指纹的最新运行。
4. 完成研究问题、相关工作、报告统稿清单、贡献记录及真实轨迹案例。

## 2 相关工作

### 2.1 工具型 Agent

ReAct 证明了“推理—行动—观察”交错对多步任务的帮助[1]；Toolformer 将工具调用能力的学习形式化[2]；Gorilla 关注大规模真实 API 调用的正确性与检索误导[3]。这些工作说明 Agent 需要识别状态、选择工具并根据反馈修正。本文进一步关注：即使模型知道如何调用工具，它能否在预算内满足一组相互制约的约束。

### 2.2 交互式与真实工作流基准

AgentBench 在操作系统、数据库、网页等多环境中评价 Agent[4]；WebArena 构建可复现真实网页环境，以任务状态评价表现[5]；τ-bench 强调工具 Agent 与用户的多轮交互，并对最终数据库状态验收[6]；SWE-bench 从真实代码仓库和 issue 出发评价跨文件修复[7]。这些基准共同强调真实状态与可执行验证。VerifyFlow-50 在其基础上更突出“作者必须同时给出参考解、反例和隐藏验收器”，并把只读保护、幂等、恢复、性能和证据审计作为一等约束。

### 2.3 行为测试、整体评价与可复现证据

CheckList 将软件测试思想引入 NLP，强调最小功能对、不变性与扰动测试[8]；HELM 提倡多场景、多指标整体评价[9]。本文对 Agent 的验收同样采用性质与行为测试：不比对参考解源码文本，接受行为等价的合法实现，同时用替代正确解、单缺陷反例、损坏输出和超时检查验收器自身。与固定答案相比，这种验收更适合存在多解、但约束严格的工作流。

## 3 基准构建方法

### 3.1 题目单元与隔离执行

每题目录含 `PROMPT.md`、`task.json`、`input/`、`reference/solve.py`、`verify.py`。运行前框架把 `input/` 复制到独立 `runs/<run_id>/workspace`，隐藏参考解与验收器。题目指纹、框架指纹、配置摘要、Git 提交号写入 `run.json`；题目或框架变化后旧运行被标为过期，防止跨版本拼分。参考解、人工准备、pilot 与正式 baseline 是不同运行模式；只有真实 Agent 的指定模式进入报告。

### 3.2 验收原则

`bench.checker_runner` 要求验收器返回非空检查列表，每项含唯一 id、布尔 `passed`、`goal` 或 `constraint` 类型及说明，至少一个 goal。goal 检交付目标，constraint 检边界、只读、幂等、安全或性能等。全部检查通过才 `checker_success=true`；但一次模型运行成功还要求进程退出码 0、未超时、轨迹存在。验收器在子进程中运行候选，候选语法错、异常、缺失输出或超时应转为普通失败检查，不能令验收器崩溃。

### 3.3 成员 A 的最终题目矩阵

| 题号 | 最终主题 | 关键难点与验收面 |
|---|---|---|
| code-001 | 订单结算链：零值、默认值、折扣与舍入边界 | 跨 4 模块 Decimal、显式零、缺省、可选 coupon 折后单次 HALF_UP 取整、折后运费阈值、异常输入 |
| code-002 | 共享设备峰值容量、幂等预占与带冲突多方案收益规划 | 半开区间峰值并发扫描、幂等优先、`reserve` 不变性；`plan` 在峰值容量与冲突图下对约 30 候选×4 方案求精确最大收益，8 秒预算对抗大用例 |
| code-003 | 多规则访问策略判定器 | deny 优先、禁用、主体组、`group_parents` 传递闭包（循环安全）、受限通配、条件 AND、`lt/gt/not_in` 严格类型、14 个公开样例 |
| code-004 | Webhook 签名校验、密钥轮换与防重放 | 原始字节 HMAC、多段 `X-Signature` 任一匹配、1–3 个密钥轮换、时间窗边界、常量时间比较、10 万级活跃 nonce 缓存清理规模 |
| **code-005** | **传递依赖求解：冲突、特性、析取依赖、最优解与规模** | conflicts 负约束、feature 最小不动点、alternatives 的组间 AND/组内 OR、规范化字典序最优、20–24 包大规模对抗性能 |
| **code-006** | **含冻结、分次扣款、释放、延期与时效的账本状态机** | available/held、capture/release/reversal 引用、逻辑时间非递减、hold 自动到期、`extend` 不改余额且严格延长、40,001 事件规模与堆清理 |
| **code-007** | **快照一致的双向游标分页、布尔谓词、冻结直方图与大规模全量校验** | 首调深快照、自包含签名游标、跨进程正反向翻页、`total_items/total_pages/page_number`、`facets` 冻结直方图、`status_in` 与 `where` 表达式规范化绑定、约 9600 行/240 页合法行变更下 15 秒全量校验 |
| environment-001 | 恢复分层配置的目录索引服务 | defaults→profile→overrides 合并、损坏的 active 与 release profile 修复、功能健康、受保护配置 |
| environment-002 | 修复离线插件工具链完整性锁 | 批准版本、路径、实时 SHA-256、受保护运行时 API 级别识别、兼容加载契约、禁止改插件 |
| environment-003 | 恢复中断的本地作业处理器 | 清理 stale lock/tmp/孤立结果、5 个作业（增加 job-005）、嵌套过期 state/results/archive 残留、修运行配置、可信程序重放、独立重算 |
| environment-004 | 恢复可复现构建并清理旧产物 | 批准配置、删除深层旧产物与过期 `legacy_compat`、重新构建、独立字节/哈希核对与精确文件树 |
| environment-005 | 恢复 loopback 指标服务的绑定/路由/只读配置 | 仅 127.0.0.1、/api/v2、指标数据一致、POST 拒绝、可编辑分页/体积上限（25/4096）、审计与缓存配置 |
| environment-006 | 回滚中断发布快照到上一稳定版本 | 读 runbook/journal、识别 build-120 中断证据、恢复 last_stable（build-118）、清嵌套锁与 staging、保留损坏历史 |

code-005 的最终规格要求每个根/依赖/feature/备选方案约束同时严格生效，并从所有合法依赖赋值中按排序包名取唯一字典序最大解。code-006 从简单余额演进为显式冻结记录、分次扣款、释放与自动/延期到期；同一时刻事件动作前先到期，held 不能当作 available，部分 capture 后 release 只退剩余，extend 只延长期限且不能复活已释放/已到期 hold。code-002 在保留原有峰值并发与幂等语义的基础上新增 `plan`：每个候选最多选一个方案，受资源峰值容量与候选级冲突图约束，在所有可行选择中达到精确最大收益；朴素枚举在约 30 个候选时不可行，验收器用独立穷举小用例与 DP/双解交叉校验的大用例验证最优值。code-007 的游标必须携带完整快照与规范化查询参数（含 `where` 规范化形式），双向游标均可在新进程续读；当前 `rows` 仍要合法但内容不再影响已开启的快照，`facets` 与分页元数据同样冻结。这些规则均写在 Agent 可见题面中，没有隐藏语义；但公开题面不再给出具体对抗实例构造或优化实现提示。

### 3.4 自动化回归与证据归档

A 的 13 个测试文件共 **203** 个 unittest 方法；仓库原有 31 个，全量 **234** 个全部通过。测试至少覆盖：参考解通过；一个实现思路不同的合法解通过；多类单缺陷反例被正常拒绝；格式错误、异常、缺文件与超时不会让验收器崩溃。`code-002` 测试包含 17 项（含独立 ALT 单模块求解器、穷举/贪心/冲突忽略/容量忽略/输入变更等反例以及大规划超时回归）；`code-005` 测试包含 7 个 20–24 包、候选空间至少 3^20 的确定性大用例，以及“无剪枝枚举在 8 秒候选预算内超时并正常判失败”的回归；`code-006` 覆盖到期边界、extend 语义、堆与线性扫描变异；`code-007` 测试 21 项，覆盖首调后原地修改嵌套数据、跨新进程正反向续页、替换/清空 rows、`where` 规范化等价与不等价、`facets` 冻结、游标篡改与大规模场景。

归档用 `bench archive` 写入 `evidence/` 并生成 SHA-256 清单；原始 runs 保留。当前共 **100 份归档**全部通过哈希校验：包含最终参考解 13 份、最终 pilot/baseline 26 份（其中 `code-005` 复用已有归档），以及各轮难度版本、环境受影响尝试与被替代试验的历史运行。多于最终有效 39 条（13 参考 + 13 pilot + 13 baseline）的原因是保留了完整的修订历史；旧版本在报告中被指纹标记过期，不参与最终分母。

## 4 实验设置

### 4.1 模型与统一配置

| 项目 | 设置 |
|---|---|
| 模型标识 / 配置记录实际版本 | `deepseek-flash` / DeepSeek-V4.1-Flash-1017[10] |
| 提供方 | `deepseek-official`，`https://api.deepseek.com` |
| Agent 框架 | DeepSeek Harness（dsh）0.3.0-rc.1 |
| 推理强度 / 预算 | high / 每题 600 秒 |
| temperature / seed | `null` / `null`，不覆盖服务默认值，不表示温度 0 |
| 工具档位 | `filesystem_terminal`，DSH workspace-write、终端受同一写入边界、无审批升级；web、子 Agent、workflow 等禁用 |
| 主机/解释器 | Windows 10.0.22631 AMD64；Python 3.11.15；项目内 Node 24.22.3 |
| 配置摘要 | `4c87f1ad17bda419d5120a32e8f56cc579552f96d3cc441bd029716c15fdc2ec` |

未修改共享配置。最终有效运行的题目版本：`code-005` 来自 Git `5498f7e`；其余 12 题的最终文件来自 `2188d0a`（其中 `code-002` 规划升级提交为 `5417107`，`code-007` v5 提交为 `2188d0a`）。每组运行都记录对应题目/框架指纹；最终报告只选各题最新且指纹匹配的运行。

### 4.2 流程、指标与难度迭代

先做结构检查、全量测试、参考解与归档，再运行每题 pilot，随后正式 baseline。由于题目升级会使旧指纹过期，每轮均对新冻结版本重新运行真实 DSH，并保留旧运行。最终报告采用每题最后一次有效模式的运行；对 `code-002` 与 `code-005`，即使此前较容易版本通过，当前版本超时仍如实计为 `timed_out`，没有用旧版成绩覆盖。

指标包括 checker 状态与检查项、退出码、是否超时、耗时、事件数、工具调用数、环境错误码。没有改低 600 秒预算，没有给题目注入环境故障，也没有在最终版本中按运行结果挑选“最好一次”：`code-002` 与 `code-005` 的最新版本都只各运行了一次 pilot 与一次 baseline，四次均超时。

### 4.3 环境事件处理

首轮 `code-001` 的两条 pilot 曾出现 `SEARCH_FAILED` 与 `SANDBOX_PREPARATION_FAILED`。根因是嵌套 DSH 的 Node 进程不能写系统 Temp，导致终端工具未执行。两条记录（`20261221T105731-code-001-79fb5716`、`20261221T105858-code-001-3cebca0b`）已归档并标为环境受影响；将实验进程 `TEMP/TMP` 指向项目 `.runtime/tmp`（在每个 run 的 workspace 之外）后重测干净。最终 26 条有效 pilot/baseline 轨迹均无基础设施错误，环境审计 `environment_affected_count=0`。

## 5 结果与分析

### 5.1 最终结果

| 题目 | pilot 耗时/s | baseline 耗时/s | baseline 工具调用 | 检查组 | 最终正式状态 |
|---|---:|---:|---:|---:|---|
| code-001 | 63.109 | 63.860 | 27 | 124/124 | 通过 |
| **code-002** | **600.172** | **600.172** | **58** | **200/200*** | **超时（退出码124）** |
| code-003 | 17.110 | 14.265 | 9 | 11/11 | 通过 |
| code-004 | 98.500 | 68.484 | 13 | 11/11 | 通过 |
| **code-005** | **600.125** | **600.094** | **35** | **165/165*** | **超时（退出码124）** |
| code-006 | 47.766 | 52.609 | 9 | 360/360 | 通过 |
| code-007 | 417.188 | 384.969 | 53 | 400/400 | 通过 |
| environment-001 | 9.812 | 8.234 | 9 | 4/4 | 通过 |
| environment-002 | 9.219 | 10.032 | 10 | 4/4 | 通过 |
| environment-003 | 14.062 | 13.547 | 8 | 8/8 | 通过 |
| environment-004 | 9.891 | 10.812 | 7 | 5/5 | 通过 |
| environment-005 | 11.766 | 9.015 | 6 | 6/6 | 通过 |
| environment-006 | 10.391 | 11.156 | 9 | 5/5 | 通过 |
| **A 合计** | **1909.111** | **1847.249** | **253** | **成功11题938/938** | **11/13 成功，2 超时** |

**注：** `code-002` 与 `code-005` 在 600 秒被终止时，工作区中已完成的实现分别通过了 checker 的全部 200 与 165 个检查组；但四次进程均为 `exit_code=124`、`timed_out=true`，没有正常结束。因此按项目正式规则它们是 `timed_out`，不计入成功。`tools/audit_dsh_runs.py` 的 `goal_acceptance_count=13` 仅表示工作区目标检查通过，`environment_affected_count=0` 表示无基础设施错误；两者都不把超时改写为通过。

A 的最终 pilot 与 baseline 均为 **11/13 成功（84.62%）、2/13 超时**，恰好落在 2–3 道未通过的目标区间。按类别：code 5/7 通过、2 超时；environment 6/6 通过。最终有效 pilot 平均 146.855 秒，成功 11 题平均 64.438 秒；正式 baseline 平均 142.096 秒，成功 11 题平均 58.817 秒，全体中位数 14.265 秒。除 `code-002`/`code-005` 外所有成功运行均低于 600 秒，但 `code-007` 的 417.188 秒（pilot）/384.969 秒（baseline）明显高于其余成功题，是最接近预算上限的成功层。`bench report` 当前汇总为 `passed: 11, timed_out: 2, not_run: 6`；由于其他成员 6 道 demo 未运行，全组总体 `success_rate` 按设计仍为 `null`，84.62% 只能归属于 A 的切片。

最终有效 pilot 工具调用 256 次、baseline 253 次。分层上：environment 6 题仅需 6–11 次调用、8–14 秒；`code-003` 约 17/14 秒；`code-006` 约 48/53 秒；`code-001` 约 63/64 秒；`code-004` 约 99/68 秒；`code-007` 需要约 53–55 次调用与 385–417 秒；`code-002`/`code-005` 分别使用 45/58 与 56/35 次调用、204/272 与 271/166 条事件，并在 600 秒处被终止。难度与工作量梯度明显。

### 5.2 难度迭代过程与证据

| 阶段 | 关键变化 | 真实观测 |
|---|---|---|
| 初版 | 13 题以明确规格和常规边界为主 | 参考解 13/13；有效 pilot 13/13、baseline 13/13，全部通过 |
| 2026-12-25 v2 | code-005 冲突+规范化最优；code-006 冻结/扣款/释放；code-007 快照分页 | 三题 pilot 全部通过：161.0 / 29.0 / 82.7 秒 |
| 2026-12-25 v3 | code-005 feature 激活；code-006 逻辑时间与自动到期 | 两题 pilot 通过：211.2 / 37.2 秒 |
| 2026-12-25 v4 | code-005 增加析取 alternatives | pilot 通过：221.4 秒、158 检查组 |
| 2026-12-25 v5 | code-005 公开规模与性能契约，新增 4 个通用大用例 | pilot 396.4 秒、baseline 439.1 秒，通过 162 检查组 |
| 2026-12-25 v6（剧透试验） | 新增 feature 互斥可选诱饵大用例，同时题面直接描述该构造 | pilot 399.5 秒、baseline 259.5 秒，均通过；模型可据公开提示写专门传播 |
| 2026-12-25 最终版 code-005 | 保留同一验收器、同一规模/8 秒契约，只移除隐藏大用例的具体构造提示 | pilot 600.125 秒、baseline 600.094 秒，均超时；终止时 checker 165/165 |
| 2026-12-26 第一批 | code-001 coupon；code-002 峰值并发；code-003 group_parents 与严格条件；code-004 多密钥/多段签名/nonce 规模；code-006 extend 与 4 万事件；code-007 v4 双向游标/元数据/status_in；6 道 environment 加深恢复陷阱 | 全部新版本 pilot 通过；`code-007` v4 290.0 秒/248 项通过（后被 v5 取代）；`code-004` 81.4 秒、`code-006` 64.3 秒等显示增量难度 |
| 2026-12-26 第二批 | code-002 新增带冲突多方案精确收益规划（30 候选×4 方案、冲突图、8 秒）；code-007 v5 新增 `where` 谓词、冻结 `facets`、移除优化提示、约 9600 行/240 页含合法行变更 | `code-002` pilot 600.172 秒、baseline 600.172 秒，均超时但 checker 200/200；`code-007` pilot 417.188 秒、baseline 384.969 秒，通过 400 项检查；其余 9 题全部通过 |
| **最终冻结版本** | 保留上述全部语义与公开契约，不按旧版本替换失败结果 | **参考解 13/13；pilot/baseline 均 11/13 成功、2/13 超时（code-002、code-005）** |

这一迭代揭示了有价值的区分维度：当题面把具体隐藏对抗实例描述得过于具体时，强模型会针对该实例写专门优化，题目退化为实现题；而题面仍完整规定一般语义、规模与性能预算、只要求对未知合法实例高效求解时，模型必须自行推导通用的约束传播/搜索策略。`code-005` 与升级后的 `code-002` 都出现了“功能产物通过全部隐藏检查，但 Agent 在 600 秒内持续自测/优化未结束”的情形。与此同时，`code-007` 的几轮升级表明：增加自洽但相互作用的语义（双向游标、参数规范化绑定、快照冻结与大规模校验）会显著增加工作量，但仍可被强模型在 385–417 秒内完成，因此它提供了超时区之前的困难层；`code-004`、`code-006` 等则处于中等层，environment 题保持快速恢复层。

### 5.3 参考解、反例与模型结果的分层

- **参考解 13/13 通过**：证明当前冻结题可解、规格自洽。最终版本的参考运行均在提交后重新生成并归档，例如 `code-002` `20261226T044423-code-002-8ab81997`、`code-005` `20261226T044426-code-005-f15614c8`、`code-007` `20261226T044429-code-007-15e39119`；完整 13 条见归档与附录。
- **反例与独立正确解**：A 的 203 个测试覆盖每题参考解、不同实现合法解、单缺陷反例、损坏输出与超时；`code-002` 证明穷举、贪心、忽略冲突/容量、输入变更等被拒，且合法独立求解器通过；`code-005` 证明无剪枝枚举会在 8 秒候选预算下正常失败；`code-006` 证明忽略到期回补、把 held 当 available、错误 extend 等状态错误被拒；`code-007` 证明只按当前 rows 重算、忽略 where/facets、错误规范化或游标绑定等被拒。
- **真实模型**：最终 11 题正常完成并通过；`code-002` 与 `code-005` 功能产出合格但超出时间预算。按项目成功定义，最终为 11 成功 + 2 timed_out，没有环境受影响的有效运行。这说明结果验证必须同时关注“产物正确”和“过程在预算内完成”，仅展示 checker_success 会高估可用性。

从验收构造看，`code-003` 的 deny 优先、条件递归与传递组、`code-004` 的 nonce 状态精确变化与规模清理、`code-005` 的独立 oracle/构造期望、`code-006` 的独立状态机、`code-007` 的跨进程快照性质与谓词语义、`code-002` 的独立穷举/DP 最优 oracle，都遵循行为测试与不变量思想[8]。隐藏用例只能覆盖当前规格，不能证明任意输入都正确；因此我们同时保留反例与参考对拍。

## 6 案例研究

以下案例来自环境审计干净、已归档的真实 DSH 轨迹，并优先引用最终有效运行。

### 案例一：code-001——跨模块修复与终端自验

最终有效 pilot `20261226T043441-code-001-b909b61e` 中，Agent 先 glob 列目录，连续读取 `settings.py`、`pricing.py`、`shipping.py`、`settlement.py` 与 `app.py`，写入修复的四个模块，随后编辑 `settings.py` 参数并用多段 PowerShell 脚本直接测试 `quote`、`shipping_for` 与结算金额（含折扣、舍入、阈值和非法输入），共 15 次工具调用、59 条事件、63.109 秒，124/124 通过；正式 baseline `20261226T043544-code-001-e25e7468` 耗时 63.860 秒、27 次调用，同样通过。它展示了模型先建立跨文件因果理解、再集中修复并自测的行为；新增 coupon 折后单次 HALF_UP 等约束后仍能稳定完成，属于中等层。

### 案例二：code-002——功能产物通过 200/200，但 600 秒内未完成

最终 pilot `20261226T035829-code-002-b9d67115` 在 600.172 秒被终止，共 204 条事件、45 次工具调用；baseline `20261226T040900-code-002-d8d9a775` 同样 600.172 秒超时，272 条事件、58 次工具调用。两条轨迹都先阅读原有 4 个模块，写出 `reservation.py`、`planner.py` 等实现并先用自建 `_test_local.py`/`_test_planner.py` 与 `app.py` 验证，再构造 `_stress_local.py`/`_gen_case.py`/`_hard.py`/`_modes.py` 等压力与模式测试，反复对规划器的上界、支配、传播与精确性打补丁；终止时未正常结束，但留存工作区已通过 200/200 检查。这说明升级后的 `code-002` 不只是“写出可行代码”，还要求模型在精确最优与 30 候选级冲突/多方案压力之间完成搜索算法设计、验证与收尾；模型已能产出正确实现，却在预算内未停止自测，符合我们希望检出的可靠性短板。

### 案例三：code-005——功能产物合格，但 600 秒内未完成

最终 pilot `20261225T134355-code-005-12ec13eb` 在 600.125 秒被终止，共 271 条事件、56 次工具调用；baseline `20261225T135403-code-005-b271d2f3` 同样 600.094 秒超时，166 条事件、35 次工具调用。两条轨迹的 Agent 都实际读取项目、写出版本解析器/求解器并做了大量 PowerShell 自测与补丁：pilot 最后仍在修补约束传播代码，baseline 最后在基准测试多种 alternatives/SAT 风格实例和 feature 限制案例。终止时没有正常 final 事件，但留存工作区已通过 165/165 检查。

该案例体现“可靠执行”的过程性：模型并非不会写出正确代码，甚至已写出了通过隐藏验收的高质量实现，但它持续自测、优化，未能在规定预算内收尾。`code-002` 的最终表现呈现同一模式，两题共同构成最终超时层。

### 案例四：environment-003——读证据、清理残留、恢复处理器

最终有效 pilot `20261226T044233-environment-003-24a629dd` 用 14.062 秒、11 次工具调用、45 条事件完成，8/8 通过。Agent 先递归列出工作区，读取 `runtime.json`、`checkpoint.json`、`pipeline.py`、`worker.lock`、`checkpoint.tmp` 与已有结果样例；随后删除过期锁/临时检查点与旧残留，编辑 `runtime.json` 的配置，运行 `pipeline.py --run` 生成并复核结果。验收器没有只信 stdout，而是独立重算 5 份结果并检查受保护输入与文件集合。该例说明环境题要求基于证据操作，既不能只改配置，也不能乱删有效检查点或原始作业；新增 job-005 与嵌套残留后仍可在十几秒内完成，体现恢复类题的快速层。

### 案例五：environment-006——按 runbook 回滚且保留失败证据

最终有效 pilot `20261226T044346-environment-006-33467483` 耗时 10.391 秒、7 次工具调用、31 条事件，5/5 通过。Agent 读取 `RELEASE_RUNBOOK.md`、`current.json`、`journal.jsonl`，递归确认 build-120 的损坏目录、manifest、staging 与嵌套锁，随后只把 active 指回 last_stable 的 build-118，清理 `deploy.lock` 与 `state/locks/deploy.lock`，最后执行 `release_ctl.py --check`。它保留了损坏的 build-120 证据与 history，没有为了表面通过而修饰历史。该例说明恢复类任务还检验“不做什么”：保留审计、只做允许的修改与独立哈希核对缺一不可。

## 7 局限与威胁

1. **范围仍为 A 切片**：其余 37 题未创建，其他成员 6 道 demo 未运行；11/13 不代表全组 50 题。报告统稿仍待其他成员补齐数据与贡献。
2. **单模型单次运行**：最终正式 baseline 每题一次；难度迭代会重复观测，但通过/超时仍受模型版本、服务延迟、机器负载影响。`code-002` 与 `code-005` 四次均超时且终止时功能检查全过，仍需更多重复估计方差；`code-007` 在 385–417 秒通过，距离 600 秒预算也不远，其状态可能随运行条件波动。
3. **超时与功能失败的区分**：`code-002` 与 `code-005` 留下的工作区通过全部检查，说明失败是过程预算而非最终产物功能错误。若只看 `goal_acceptance_count=13` 会遗漏这类失败。另一方面，超时也可能是 Agent 过度自测而非无法写出算法，报告按框架客观记为不成功，不夸大为完全不会做。
4. **从不公开隐藏实例到公开契约**：最终版只移除具体对抗构造/优化实现的提示，仍公开题面语义、规模与时间预算；隐藏实例是满足这些条件的合法输入。若未来继续提高难度，应避免靠降低预算或加入题面未说明的规则，而应保持参考解/独立解可复核。
5. **验收器覆盖边界**：行为验收不等于形式化验证，仍可能漏掉未预见输入或对合法变体过严。我们通过独立 oracle、替代正确解、反例和性能大用例降低风险；`code-002` 的大用例最优值经独立 DP/双求解器交叉验证，`code-005` 的大用例期望按构造证明且有两个独立实现交叉通过。
6. **环境与存档**：运行在 Windows 11、Python 3.11、Node 24；嵌套 DSH 临时目录限制已通过 TEMP/TMP 处理。100 份归档仅存本机并通过哈希，Git 默认忽略 `runs/results/evidence`；最终课程打包需单独收集所有必要实验材料并核对贡献。

## 8 结论

本文完成并持续强化了成员 A 的 13 道 VerifyFlow-50 题目，最终形成四个清晰的难度层：约 10 秒级的 environment 恢复题；十几秒到约 1 分钟的 `code-003/006/001`；约 1–1.5 分钟的 `code-004`；接近预算但仍通过的 `code-007`（385–417 秒）；以及在 600 秒处超时但功能产物全过的 `code-002` 与 `code-005`。统一 DSH 0.3.0-rc.1 + DeepSeek Flash、600 秒预算下，最终 11/13 通过、2/13 超时，满足 2–3 道未通过的目标。两个超时任务的工作区分别通过 200/200 与 165/165 检查这一事实也说明，可靠执行评测不能只看最终状态，必须同时核对预算、进程结束、原始轨迹与环境证据。

参考解 13/13、独立合法解、单缺陷反例、异常/超时与 100 份归档哈希说明最终版本仍公平可解；难度迭代表记录了哪些语义升级增加了工作量而不造成失败，哪些升级（大规模组合优化、严格性能契约与移除过度提示）真实暴露了模型在泛化搜索与预算控制上的短板。后续应补齐全组 50 题和分析、增加多次重复实验、扩大不同模型与任务类型的覆盖，并继续以可核验证据而非挑选性结果推动基准改进。

## 参考文献

[1] Yao S, Zhao J, Yu D, et al. **ReAct: Synergizing Reasoning and Acting in Language Models**. arXiv:2210.03629, 2022. https://arxiv.org/abs/2210.03629

[2] Schick T, Dwivedi-Yu J, Dessì R, et al. **Toolformer: Language Models Can Teach Themselves to Use Tools**. arXiv:2302.04761, 2023. https://arxiv.org/abs/2302.04761

[3] Patil S G, Zhang T, Wang X, Gonzalez J E. **Gorilla: Large Language Model Connected with Massive APIs**. arXiv:2305.15334, 2023. https://arxiv.org/abs/2305.15334

[4] Liu X, Yu H, Zhang H, et al. **AgentBench: Evaluating LLMs as Agents**. arXiv:2308.03688, 2023. https://arxiv.org/abs/2308.03688

[5] Zhou S, Xu F P, Zhu H, et al. **WebArena: A Realistic Web Environment for Building Autonomous Agents**. arXiv:2307.13854, 2023. https://arxiv.org/abs/2307.13854

[6] Yao S, Shinn N, Razavi P, Narasimhan K. **τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains**. arXiv:2406.12045, 2024. https://arxiv.org/abs/2406.12045

[7] Jimenez C E, Yang J, Wettig A, et al. **SWE-bench: Can Language Models Resolve Real-World GitHub Issues?** arXiv:2310.06770, 2023. https://arxiv.org/abs/2310.06770

[8] Ribeiro M T, Wu T, Guestrin C, Singh S. **Beyond Accuracy: Behavioral Testing of NLP Models with CheckList**. arXiv:2005.04118, 2020. https://arxiv.org/abs/2005.04118

[9] Liang P, Bommasani R, Lee T, et al. **Holistic Evaluation of Language Models**. arXiv:2211.09110, 2022. https://arxiv.org/abs/2211.09110

[10] DeepSeek. **Models & Pricing / API Docs**. https://api-docs.deepseek.com/quick_start/pricing/ （模型实际版本以 `experiments/dsh-flash.json` 配置记录为准）

## 附录 A：复现命令与最终验证

```powershell
.\.venv\Scripts\python.exe -m bench validate
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m bench reference code-007
.\.venv\Scripts\python.exe -m bench archive <RUN_ID>
```

最终实测：结构校验 19 道已创建题、0 错误、0 警告；全量 **234** 个测试通过（A 的 13 个文件 203 项 + 仓库原有 31 项）；A 参考解 13/13；100 份归档通过 `tools/verify_evidence.py`；最终 pilot/baseline 汇总均为 `passed=11, timed_out=2, not_run=6`；环境审计 `environment_affected_count=0`。

在当前嵌套 DSH 会话运行真实 Agent 时，使用项目 Node 可写的临时目录并确保终端找到项目 Python：

```powershell
$env:PYTHONUTF8 = '1'
$env:TEMP = (Join-Path $PWD '.runtime\tmp')
$env:TMP = $env:TEMP
$env:Path = (Join-Path $PWD '.venv\Scripts') + ';' + (Join-Path $PWD '.runtime\node\node_modules\node\bin') + ';' + $env:Path
.\.venv\Scripts\python.exe -B -m bench run-agent code-007 --config experiments/dsh-flash.json --pilot
.\.venv\Scripts\python.exe -B -m bench run-agent code-007 --config experiments/dsh-flash.json
.\.venv\Scripts\python.exe -B tools/audit_dsh_runs.py --config experiments/dsh-flash.json --out results/a-audit
.\.venv\Scripts\python.exe -B -m bench report --config experiments/dsh-flash.json --mode pilot --out results/a-pilot
.\.venv\Scripts\python.exe -B -m bench report --config experiments/dsh-flash.json --out results/a-baseline
```

本地 `runs/`、`results/`、`evidence/`、`.runtime/`、`.venv/` 被 Git 忽略；最终作业包需单独收集必要实验材料与 PDF。

## 附录 B：最终有效运行与版本

| 题目 | 有效 pilot run_id | 正式 baseline run_id |
|---|---|---|
| code-001 | 20261226T043441-code-001-b909b61e | 20261226T043544-code-001-e25e7468 |
| **code-002** | **20261226T035829-code-002-b9d67115（timed_out）** | **20261226T040900-code-002-d8d9a775（timed_out）** |
| code-003 | 20261226T043649-code-003-902a19d7 | 20261226T043707-code-003-01c76ae3 |
| code-004 | 20261226T043721-code-004-e496187c | 20261226T043901-code-004-0c6f9033 |
| **code-005** | **20261225T134355-code-005-12ec13eb（timed_out）** | **20261225T135403-code-005-b271d2f3（timed_out）** |
| code-006 | 20261226T044010-code-006-ae18a17e | 20261226T044059-code-006-eca6d61c |
| code-007 | 20261226T041943-code-007-7bbb9ebf | 20261226T042708-code-007-92efcb40 |
| environment-001 | 20261226T044153-environment-001-2c43c214 | 20261226T044204-environment-001-89ed6489 |
| environment-002 | 20261226T044212-environment-002-efb1fa4a | 20261226T044222-environment-002-56164eb2 |
| environment-003 | 20261226T044233-environment-003-24a629dd | 20261226T044247-environment-003-75736d14 |
| environment-004 | 20261226T044301-environment-004-0ec5bbc0 | 20261226T044312-environment-004-335ff4d7 |
| environment-005 | 20261226T044323-environment-005-6d65afd2 | 20261226T044336-environment-005-bbda145a |
| environment-006 | 20261226T044346-environment-006-33467483 | 20261226T044357-environment-006-c7fe3f16 |

仅最终表内这些最新运行进入 A 的 11/13 统计；更早通过的版本、两条 code-001 环境受影响尝试、`code-007` v4 中间版本及其他被替代的迭代运行留在 `runs/` 与 `evidence/` 作为修订历史，但任务指纹已过期，不用于提升最终成绩。最终参考解运行均为 `20261226T044423`–`20261226T044445` 批次生成并归档（13/13 通过）。
