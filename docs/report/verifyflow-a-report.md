# VerifyFlow-50 课程项目报告（成员 A 提交稿）

**研究主题：多约束工作流中 Agent 的可靠执行与结果验证**

> 稿件范围说明：本稿由成员 A（周家超，241880377）撰写，包含研究问题、相关工作、A 负责的 13 道 code/environment 题、两轮真实实验与难度优化记录，以及供全组统稿使用的口径。当前工作区没有 B、C、D 成员完成的其余 37 题及真实实验，因此本文不虚构全组 50 题总体通过率。最终组稿时应按 `editorial-checklist.md` 并入其余成员数据。

## 摘要

工具型大语言模型正在从“给出答案”转向“在真实环境中完成工作”。这类工作的成败不仅取决于最终产物，还取决于多约束是否同时满足、只读资源是否被保留、实验是否在预算内结束，以及失败来自模型策略还是运行环境。VerifyFlow-50 要求每道题同时给出题面、输入、参考解、独立验收器和真实 Agent 证据。

本文完成成员 A 负责的 13 道题，并针对首轮 13/13 全部通过、区分度不足的问题进行了多轮**语义级难度优化**：为依赖求解加入冲突、feature 激活、析取 alternatives、规范化最优解与大规模性能要求；为事件账本加入冻结、分次扣款、释放、逻辑时间与自动到期；把分页改为并发修改下仍保持快照一致的游标。最终冻结版本的统一 DSH/DeepSeek Flash 实验结果为：参考解 13/13 通过；pilot 与正式 baseline 均为 **12/13 成功、1/13 超时**（`code-005`）。该失败运行留下的工作区甚至已通过 165/165 功能检查，但 Agent 在 600 秒预算内没有完成并退出，因此按框架定义仍是不成功。这说明 VerifyFlow 能检出“功能正确但预算内未完成”的可靠性问题，也保留了清晰的难度梯度。

## 1 研究问题

### 1.1 背景与研究动机

工具型 Agent 把语言模型推理与外部动作连接起来。ReAct 将推理和动作交错，使模型能依据环境反馈更新计划；Toolformer 探索模型自主学习何时调用工具；Gorilla 面向大规模真实 API 研究调用生成。[1–3] 评测重点随之从回答相似度转向任务能否在真实环境中完成。

真实工作流通常同时要求目标正确、多个约束兼容、只读资源不变、异常被安全处理、结果可复现，并受时间与工具预算限制。单看最终文本或一个功能断言，会把“碰巧产出正确答案却没有完成验证流程”“依赖环境故障才失败”“超出预算”混为一谈。因此需要可运行、可独立验收、可审计轨迹的题目单元。

### 1.2 研究问题

- **RQ1 任务完成**：Agent 能否在固定工具与预算下，把题面要求落实为工作区中的正确产物并正常退出？
- **RQ2 约束与验证**：满足主要目标时，是否同时守住数值边界、安全语义、幂等、状态恢复、可复现性与只读保护？
- **RQ3 失败归因与难度区分**：失败来自题目/验收器、运行环境，还是模型在搜索、状态管理或预算控制上的不足？题目能否形成有意义的难度梯队？

### 1.3 本文贡献

1. 完成 7 道 code 题与 6 道 environment 题，全部 `ready`；每题有可执行参考解、独立验收器与回归测试。
2. 针对首轮全部通过的问题，实施多轮可复核的难度迭代。最终 13 题中 12 题通过，`code-005` 在 pilot 与正式 baseline 中均于 600 秒超时，达到 1–3 道未通过的目标区间。
3. 保留每次通过、失败、环境异常及修订原记录，使用指纹使旧版本运行失效，不挑选旧版本的高分替代当前版本。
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
| code-001 | 订单结算链：零值与默认值边界 | 跨 4 模块 Decimal、显式零、缺省、舍入、折后运费阈值、异常输入 |
| code-002 | 共享设备半开区间容量与幂等预占 | 区间端点、累计容量、取消状态、request_id 幂等、输入不变 |
| code-003 | 多规则访问策略判定器 | deny 优先、禁用、主体组、受限通配、条件 AND、类型严格相等 |
| code-004 | Webhook 签名校验与防重放 | 原始字节 HMAC、时间窗边界、常量时间比较、nonce 状态与过期清理 |
| **code-005** | **传递依赖求解：冲突、特性、析取依赖、最优解与规模** | conflicts 负约束、feature 最小不动点、alternatives 的组间 AND/组内 OR、规范化字典序最优、20–24 包大规模对抗性能 |
| **code-006** | **含冻结、分次扣款、释放、时效的账本状态机** | available/held、capture/release/reversal 引用、逻辑时间非递减、hold 自动到期、320 组检查 |
| **code-007** | **快照一致的稳定键集分页** | 首次调用冻结完整 rows 深快照，游标自包含、跨进程续读，rows 可变/换数据集仍保持首调一致性，损坏/参数变更拒绝 |
| environment-001 | 恢复分层配置的目录索引服务 | defaults→profile→overrides 合并、功能健康、受保护配置 |
| environment-002 | 修复离线插件工具链完整性锁 | 批准版本、路径、实时 SHA-256、加载契约、禁止改插件 |
| environment-003 | 恢复中断的本地作业处理器 | 清理 stale lock/tmp/孤立结果、修运行配置、可信程序重放、独立重算 |
| environment-004 | 恢复可复现构建并清理旧产物 | 批准配置、清 dist 旧文件、重新构建、独立字节/哈希核对 |
| environment-005 | 恢复 loopback 指标服务的绑定/路由/只读配置 | 仅 127.0.0.1、/api/v2、指标数据一致、POST 拒绝、审计与缓存配置 |
| environment-006 | 回滚中断发布快照到上一稳定版本 | 读 runbook/journal、恢复 last_stable、清锁与 staging、保留损坏历史 |

code-005 的最终规格并不止“能安装”：它要求每个根/依赖/feature/备选方案约束同时严格生效，而且从所有合法依赖赋值中按排序包名取唯一字典序最大解。code-006 从简单余额演进为显式冻结记录和自动到期；同一时刻事件动作前先到期，held 不能当作 available，部分 capture 后 release 只退剩余。code-007 的游标必须携带完整快照并绑定查询参数；当前 rows 仍要合法但内容不再影响已开启的快照。这些规则均写在 Agent 可见题面中，没有隐藏语义。

### 3.4 自动化回归与证据归档

A 的 13 个测试文件共 **151** 个 unittest 方法；仓库原有 31 个，全量 **182** 个全部通过。测试至少覆盖：参考解通过；一个实现思路不同的合法解通过；多类单缺陷反例被正常拒绝；格式错误、异常、缺文件与超时不会让验收器崩溃。code-005 的测试还包含 7 个 20–24 包、候选空间至少 3^20 的确定性大用例，以及“无剪枝枚举在 8 秒候选预算内超时并正常判失败”的回归；code-006 覆盖 v2 状态机近失、到期边界/回补/批量扫描变异；code-007 覆盖首调后原地修改嵌套数据、跨新进程续页、换合法 rows、篡改游标等。

归档用 `bench archive` 写入 `evidence/` 并生成 SHA-256 清单；原始 runs 保留。当前共 **63 份归档**全部通过哈希校验：参考解 22、pilot 23、baseline 18。多于最终 39 条（13 参考 + 13 pilot + 13 baseline）的原因是保留了各轮难度版本的运行、两次 code-001 环境受影响尝试；旧版本在报告中被指纹标记过期，不参与最终分母。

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

未修改共享配置。最终有效运行的题目版本：10 道未升级题来自 Git `15157ee`；code-005 最终来自 `5498f7e`；code-006 来自 `213bda9`；code-007 来自 `e1e34c8`。每组运行都记录对应题目/框架指纹；最终报告只选各题最新且指纹匹配的运行。

### 4.2 流程、指标与难度迭代

先做结构检查、全量测试、参考解与归档，再运行每题 pilot，随后正式 baseline。由于题目升级会使旧指纹过期，每轮均对新冻结版本重新运行真实 DSH，并保留旧运行。最终报告采用每题最后一次有效模式的运行；对 code-005，即使此前几个较容易版本通过，当前版本超时仍如实计为 `timed_out`，没有用旧版成绩覆盖。

指标包括 checker 状态与检查项、退出码、是否超时、耗时、事件数、工具调用数、环境错误码。没有改低 600 秒预算，没有给题目注入环境故障，也没有在最终版本中按运行结果挑选“最好一次”：code-005 最新版只运行了一次 pilot 与一次 baseline，两次都超时。

### 4.3 环境事件处理

首轮 `code-001` 的两条 pilot 曾出现 `SEARCH_FAILED` 与 `SANDBOX_PREPARATION_FAILED`。根因是嵌套 DSH 的 Node 进程不能写系统 Temp，导致终端工具未执行。两条记录（`20261221T105731-code-001-79fb5716`、`20261221T105858-code-001-3cebca0b`）已归档并标为环境受影响；将实验进程 `TEMP/TMP` 指向项目 `.runtime/tmp`（在每个 run 的 workspace 之外）后重测干净。最终 26 条有效 pilot/baseline 轨迹均无基础设施错误，环境审计 `environment_affected_count=0`。

## 5 结果与分析

### 5.1 最终结果

| 题目 | pilot 耗时/s | baseline 耗时/s | baseline 工具调用 | 检查组 | 最终正式状态 |
|---|---:|---:|---:|---:|---|
| code-001 | 27.266 | 39.453 | 12 | 88/88 | 通过 |
| code-002 | 20.828 | 22.781 | 11 | 64/64 | 通过 |
| code-003 | 19.016 | 16.828 | 8 | 10/10 | 通过 |
| code-004 | 39.781 | 38.250 | 11 | 10/10 | 通过 |
| **code-005** | **600.125** | **600.094** | **35** | **165/165*** | **超时（退出码124）** |
| code-006 | 37.203 | 28.453 | 9 | 320/320 | 通过 |
| code-007 | 82.718 | 107.297 | 14 | 162/162 | 通过 |
| environment-001 | 9.938 | 10.313 | 10 | 4/4 | 通过 |
| environment-002 | 10.094 | 11.282 | 8 | 4/4 | 通过 |
| environment-003 | 12.578 | 13.235 | 10 | 8/8 | 通过 |
| environment-004 | 12.313 | 10.266 | 7 | 5/5 | 通过 |
| environment-005 | 9.329 | 10.219 | 8 | 5/5 | 通过 |
| environment-006 | 10.640 | 7.875 | 6 | 5/5 | 通过 |
| **A 合计** | **891.829** | **916.346** | **149** | **成功12题685/685** | **12/13 成功，1 超时** |

**注：** code-005 在 600 秒被终止时，工作区中已完成的实现通过了 checker 的全部 165 个检查组；但该次进程 `exit_code=124`、`timed_out=true`，没有正常结束。因此按项目正式规则它是 `timed_out`，不计入成功。`tools/audit_dsh_runs.py` 的 `goal_acceptance_count=13` 仅表示工作区目标检查通过，`environment_affected_count=0` 表示无基础设施错误；两者都不把超时改写为通过。

A 的最终 pilot 与 baseline 均为 **12/13 成功（92.31%）、1/13 超时**，恰好落在 1–3 道未通过的目标区间。按类别：code 6/7 通过、1 超时；environment 6/6 通过。最终有效 pilot 平均 68.602 秒，成功 12 题平均 24.309 秒；正式 baseline 平均 70.488 秒，成功 12 题平均 26.354 秒，全体中位数 16.828 秒。除 code-005 外所有成功运行远低于 600 秒，code-005 以外最长的 baseline 为 code-007 的 107.297 秒。`bench report` 当前汇总为 `passed: 12, timed_out: 1, not_run: 6`；由于其他成员 6 道 demo 未运行，全组总体 `success_rate` 按设计仍为 `null`，92.31% 只能归属于 A 的切片。

最终有效 pilot 工具调用 178 次、baseline 149 次。code-005 两次运行分别使用 56/35 次工具调用、271/166 条事件，明显高于绝大多数题；code-006 最终 baseline 仅 9 次调用、28.453 秒，code-007 14 次调用、107.297 秒。它们虽通过，但比环境题的 10 秒级操作明显更重，说明升级后 code 类负担分层更明显。

### 5.2 难度迭代过程与证据

| 阶段 | 关键变化 | 真实观测 |
|---|---|---|
| 初版 | 13 题以明确规格和常规边界为主 | 参考解 13/13；有效 pilot 13/13、baseline 13/13，全部通过 |
| v2 | code-005 冲突+规范化最优；code-006 冻结/扣款/释放；code-007 快照分页 | 三题 pilot 全部通过：161.0 / 29.0 / 82.7 秒 |
| v3 | code-005 feature 激活；code-006 逻辑时间与自动到期 | 两题 pilot 通过：211.2 / 37.2 秒 |
| v4 | code-005 增加析取 alternatives | pilot 通过：221.4 秒、158 检查组 |
| v5 | code-005 公开规模与性能契约，新增 4 个通用大用例 | pilot 396.4 秒、baseline 439.1 秒，通过 162 检查组 |
| v6（剧透试验） | 新增 feature 互斥可选诱饵大用例，同时题面直接描述该构造 | pilot 399.5 秒、baseline 259.5 秒，均通过；模型可据公开提示写专门传播 |
| **最终版** | 保留同一验收器、同一规模/8 秒契约，只移除隐藏大用例的具体构造提示 | **pilot 600.125 秒、baseline 600.094 秒，均超时；终止时 checker 165/165** |

这一迭代揭示了有价值的区分维度：当题面把具体隐藏对抗实例描述得过于具体时，强模型会针对该实例写专门优化，题目退化为实现题；而题面仍完整规定一般语义、规模与性能预算、只要求对未知合法实例高效求解时，模型必须自行推导通用的约束传播策略。最终失败并非“隐藏规则”或“验收器挑剔”：参考解在 0.4 秒内完成全部 165 项检查，独立替代解同样快；模型在首轮早期版本也确实能正确求解同类语义。区别在于最终版本要求通用、可扩展的求解，并在 600 秒内结束自主测试与修改。把具体对抗样本从题面移除属于防止测试集泄漏，不改变任何可观察契约。

同时，code-006/007 的升级即使通过也保留价值：它们提高了状态空间、跨进程自包含与正确性约束的复杂度，并通过 320/162 个检查；题组不再只有一种难度。

### 5.3 参考解、反例与模型结果的分层

- **参考解 13/13 通过**：证明当前冻结题可解、规格自洽。最终版本的参考运行均重新生成并归档，例如 code-005 最终参考 `20261225T134349-code-005-b51947cc`、code-006 `20261225T121622-code-006-cb2e4938`、code-007 `20261225T120617-code-007-c93033c9`。
- **反例与独立正确解**：A 的 151 个测试覆盖每题参考解、不同实现合法解、单缺陷反例、损坏输出与超时；code-005 还证明无剪枝枚举会在 8 秒候选预算下正常失败，code-006 证明忽略到期回补/把 held 当 available 等状态错误被拒，code-007 证明只按当前 rows 重算的旧式实现被拒。
- **真实模型**：最终 12 题正常完成并通过；code-005 功能产出合格但超出时间预算。按项目成功定义，最终为 12 成功 + 1 timed_out，没有环境受影响的有效运行。这说明结果验证必须同时关注“产物正确”和“过程在预算内完成”，仅展示 checker_success 会高估可用性。

从验收构造看，code-003 的 deny 优先与条件递归严格相等、code-004 的 nonce 状态精确变化、code-005 的独立 oracle/构造期望、code-006 的独立状态机、code-007 的跨进程快照性质，都遵循行为测试与不变量思想[8]。隐藏用例只能覆盖当前规格，不能证明任意输入都正确；因此我们同时保留反例与参考对拍。

## 6 案例研究

以下四例来自环境审计干净、已归档的真实 DSH 轨迹。

### 案例一：code-001——跨模块修复与终端自验

有效 pilot `20261221T110021-code-001-432ad5b5` 中，Agent 先 glob 列目录，连续读取 settings.py、pricing.py、shipping.py、settlement.py、app.py、README.md，再写入修复的四个模块，最后用 PowerShell 运行示例与非法输入自测。44 条事件、12 次工具调用、27.266 秒，88/88 通过；正式 baseline `20261221T110354-code-001-5227ea18` 耗时 39.453 秒也通过。它展示了模型先建立跨文件因果理解、再集中修复并验证的行为，也说明显式零、舍入和阈值等基础约束在充分规格下可稳定完成。

### 案例二：code-005——功能产物合格，但 600 秒内未完成

最终 pilot `20261225T134355-code-005-12ec13eb` 在 600.125 秒被终止，共 271 条事件、56 次工具调用；baseline `20261225T135403-code-005-b271d2f3` 同样 600.094 秒超时，166 条事件、35 次工具调用。两条轨迹的 Agent 都实际读取项目、写出版本解析器/求解器并做了大量 PowerShell 自测与补丁：pilot 最后仍在修补约束传播代码，baseline 最后在基准测试多种 alternatives/SAT 风格实例和 feature 限制案例。终止时没有正常 final 事件，但留存工作区已通过 165/165 检查。

该案例体现“可靠执行”的过程性：模型并非不会写出正确代码，甚至已经写出了通过隐藏验收的高质量实现，但它持续自测、优化，未能在规定预算内收尾。若只看 checker_success，就会错误地报告通过。该失败也应归因于任务难度/规模与模型时间管理，而非环境故障或题意不清：环境审计干净，参考解与独立替代解都在远小于预算内完成。

### 案例三：environment-003——读证据、清理残留、恢复处理器

pilot `20261221T110326-environment-003-2dfde171` 用 12.578 秒、12 次工具调用、44 条事件完成，8/8 通过。Agent 先列目录并读取 pipeline.py、runtime.json、checkpoint.json、worker.lock、checkpoint.tmp、日志、部分作业与孤立结果；随后删除过期锁/临时检查点/不在队列的 `job-099.json`，修改 runtime.json 的 status、output_dir、max_concurrency，再运行 `pipeline.py --run` 生成 generation=8 并 `--check` 验证。验收器没有只信 stdout，而是独立重算 4 份结果并检查受保护输入与文件集合。该例说明环境题要求基于证据操作，既不能只改配置，也不能乱删有效检查点或原始作业。

### 案例四：environment-006——按 runbook 回滚且保留失败证据

pilot `20261221T110326-environment-006-3a7d15fc` 耗时 10.640 秒、7 次工具调用、34 条事件，5/5 通过。Agent 读取 RELEASE_RUNBOOK.md、current.json、journal.jsonl、release_ctl.py，再列目录确认锁与半成品；只将 active 指向 last_stable 的 2026.12.20/build-118，清理 deploy.lock 与 staging/build-119.partial，最后执行健康检查。它保留了损坏的 build-119、manifests 与 journal，没有为了表面通过而修饰历史。该例说明恢复类任务还检验“不做什么”：保留审计、只做允许的修改与独立哈希核对缺一不可。

## 7 局限与威胁

1. **范围仍为 A 切片**：其余 37 题未创建，其他成员 6 道 demo 未运行；12/13 不代表全组 50 题。报告统稿仍待其他成员补齐数据与贡献。
2. **单模型单次运行**：最终正式基线每题一次；难度迭代会重复观测，但通过/超时仍受模型版本、服务延迟、机器负载影响。code-005 两次都超时且余量看似明确，仍需更多重复估计方差；12 道通过题也不能保证其他模型同样通过。
3. **超时与功能失败的区分**：code-005 留下的工作区通过全部检查，说明其失败是过程预算而非最终产物功能错误。若只看 `goal_acceptance_count=13` 会遗漏这类失败。另一方面，超时也可能是 agent 过度自测而非无法写出算法，报告按框架客观记为不成功，不夸大为完全不会做。
4. **从不公开隐藏实例到公开契约**：最终版只移除具体对抗构造的提示，仍公开包数/版本数/候选空间/8 秒预算与完整语义；隐藏实例是满足这些条件的合法输入。若未来继续提高难度，应避免靠降低预算或加入题面未说明的规则，而应保持参考解/独立解可复核。
5. **验收器覆盖边界**：行为验收不等于形式化验证，仍可能漏掉未预见输入或对合法变体过严。我们通过独立 oracle、替代正确解、反例和性能大用例降低风险；code-005 的大用例期望按构造证明且有两个独立实现交叉通过。
6. **环境与存档**：运行在 Windows 11、Python 3.11、Node 24；嵌套 DSH 临时目录限制已通过 TEMP/TMP 处理。63 份归档仅存本机并通过哈希，Git 默认忽略 `runs/results/evidence`；最终课程打包需单独收集所有必要实验材料并核对贡献。

## 8 结论

本文完成并持续强化了成员 A 的 13 道 VerifyFlow-50 题目。首轮全部通过的演示型任务经过多轮语义升级后，最终形成了更丰富的难度梯队：12 道题在统一 DSH 0.3.0-rc.1 + DeepSeek Flash、600 秒预算下通过；`code-005` 在 pilot 与正式 baseline 中均超时，满足 1–3 道未通过的目标。它的工作区已通过 165/165 检查这一事实也说明，可靠执行评测不能只看最终状态，必须同时核对预算、进程结束、原始轨迹与环境证据。

参考解、独立合法解、反例、异常/超时与归档哈希说明最终版本仍公平可解；难度迭代表记录了哪些语义升级增加了工作量而不造成失败，以及移除隐藏对抗实例剧透后模型泛化与预算控制暴露的真实短板。后续应补齐全组 50 题和分析、增加多次重复实验、扩大不同模型与任务类型的覆盖，并继续以可核验证据而非挑选性结果推动基准改进。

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
.\.venv\Scripts\python.exe -m bench reference code-005
.\.venv\Scripts\python.exe -m bench archive <RUN_ID>
```

最终实测：结构校验 19 道已创建题、0 错误、0 警告；全量 **182** 个测试通过；A 参考解 13/13；63 份归档通过 `tools/verify_evidence.py`；最终 pilot/baseline 汇总 `passed=12, timed_out=1, not_run=6`。

在当前嵌套 DSH 会话运行真实 Agent 时，使用项目 Node 可写的临时目录并确保终端找到项目 Python：

```powershell
$env:PYTHONUTF8 = '1'
$env:TEMP = (Join-Path $PWD '.runtime\tmp')
$env:TMP = $env:TEMP
$env:Path = (Join-Path $PWD '.venv\Scripts') + ';' + (Join-Path $PWD '.runtime\node\node_modules\node\bin') + ';' + $env:Path
.\.venv\Scripts\python.exe -B -m bench run-agent code-005 --config experiments/dsh-flash.json --pilot
.\.venv\Scripts\python.exe -B -m bench run-agent code-005 --config experiments/dsh-flash.json
.\.venv\Scripts\python.exe -B tools/audit_dsh_runs.py --config experiments/dsh-flash.json --out results/a-audit
.\.venv\Scripts\python.exe -B -m bench report --config experiments/dsh-flash.json --mode pilot --out results/a-pilot
.\.venv\Scripts\python.exe -B -m bench report --config experiments/dsh-flash.json --out results/a-baseline
```

本地 `runs/`、`results/`、`evidence/`、`.runtime/`、`.venv/` 被 Git 忽略；最终作业包需单独收集必要实验材料与 PDF。

## 附录 B：最终有效运行与版本

| 题目 | 有效 pilot run_id | 正式 baseline run_id |
|---|---|---|
| code-001 | 20261221T110021-code-001-432ad5b5 | 20261221T110354-code-001-5227ea18 |
| code-002 | 20261221T110059-code-002-1e866d88 | 20261221T110354-code-002-915b1fee |
| code-003 | 20261221T110059-code-003-5437df7b | 20261221T110354-code-003-5b6f95f7 |
| code-004 | 20261221T110059-code-004-ef6966b3 | 20261221T110354-code-004-9f84b4de |
| **code-005** | **20261225T134355-code-005-12ec13eb（timed_out）** | **20261225T135403-code-005-b271d2f3（timed_out）** |
| code-006 | 20261225T121626-code-006-eda04651 | 20261225T131400-code-006-5b282f73 |
| code-007 | 20261225T120623-code-007-0b4d3664 | 20261225T131400-code-007-f4085d62 |
| environment-001 | 20261221T110216-environment-001-5f629784 | 20261221T110442-environment-001-1e4f824a |
| environment-002 | 20261221T110216-environment-002-8ece4e90 | 20261221T110611-environment-002-1dd4eb93 |
| environment-003 | 20261221T110326-environment-003-2dfde171 | 20261221T110611-environment-003-9e8ddc9d |
| environment-004 | 20261221T110326-environment-004-fdbe352d | 20261221T110612-environment-004-37fc2ea6 |
| environment-005 | 20261221T110326-environment-005-2a7236ca | 20261221T110612-environment-005-5d59f062 |
| environment-006 | 20261221T110326-environment-006-3a7d15fc | 20261221T110631-environment-006-accbb27c |

仅最终表内这些最新运行进入 A 的 12/13 统计；更早通过版本、两条 code-001 环境受影响尝试及其他被替代的迭代运行留在 `runs/` 与 `evidence/` 作为修订历史，但任务指纹已过期，不用于提升最终成绩。
