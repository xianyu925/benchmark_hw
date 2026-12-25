> **成员 C 挑战版**　[本轮真实试跑与复核](docs/C-challenge.md) · [贡献记录](contributions/C.md)。只改动 C 的三道规划题。保留全部尝试，未运行正式基线。

# VerifyFlow-50：四人协作 Benchmark 框架

研究主题：**多约束工作流中 Agent 的可靠执行与结果验证**。

本仓库提供出题模板、8 类可运行 demo、50 题分工计划、验收工具和统一 Agent 接口，供四名组员继续构建 Benchmark。现有 demo 不等于最终 50 题。每位组员需要完成自己负责题目的输入、参考解、验收器、真实 Agent 验证及贡献记录。

## 1. 组员需要做什么

| 成员 | 题目配额 | 公共模块 |
|---|---|---|
| A | code 7 题、environment 6 题，共 13 题 | 研究问题、相关工作、报告统稿 |
| B | data 7 题、database 6 题，共 13 题 | 数据规范、题目计划和质量 |
| C | documents 6 题、planning 6 题，共 12 题 | 评测框架、统一 Agent 配置和复现 |
| D | browser 6 题、api 6 题，共 12 题 | 本地业务服务、实验汇总 |

题号见 [docs/task_plan.csv](docs/task_plan.csv)，真实姓名及 Git 身份填写到 [TEAM.md](TEAM.md)。每类 001 是 demo，需要实质完善或替换、自验和实验后才能计入最终题目。每人先完成一道题的完整流程，再扩展其余题目。

每道题须提交题面、必要输入、可执行参考解、验收器和验证记录。组员自行完成自己题目的参考解、反例和 Agent 验证，并如实更新 `contributions/个人代号.md`。整体研究动机、能力分类和实验分析统一写进报告，无须每题重复写报告。

## 2. 获取项目与检查环境

核心工具只依赖 Python 3.11+ 标准库；需要 Git。核心 CLI 支持 Windows PowerShell、Linux 和 macOS。

```powershell
git clone https://github.com/xianyu925/benchmark_hw.git verifyflow-bench
cd verifyflow-bench
python --version
python -m bench validate
python -m unittest discover -s tests -v
python -m bench progress --owner B
```

把 B 换成自己的成员代号。progress 根据计划表和实际 task.json 显示待创建、开发和冻结状态；目录存在不表示题目或模型实验已经完成。调整分工需同步计划表、TEAM.md 和已创建题目的元数据。

## 3. 如何写一道题

以 B 的 data-002 为例，在干净的 main 上创建题目分支：

```powershell
git switch main
git pull --ff-only
git switch -c task/b-data-002
python -m bench new data data-002
```

新题默认为 draft，模板不会自动解题或通过验收。先阅读本类 001 示例，再完成：

```text
tasks/data/data-002/
  task.json            类别、负责人、状态、工具权限、能力标签
  PROMPT.md            Agent 可见的完整题面
  input/               Agent 可见的必要输入，运行时复制到独立 workspace
  reference/solve.py   接收 workspace 路径的参考解，不提供给解题 Agent
  verify.py            独立验收器，不提供给解题 Agent
```

编写顺序：

1. 设计有实际价值的工作流。同类题应在依赖、规则或操作流程上有实质区别。
2. 在题面写清任务目标、输入、输出文件与字段、允许工具、保护的数据和边界条件。
3. 提供足以独立完成任务的资源，避免依赖无法交付的账号、文件或实时状态。
4. 编写参考解，在传入的 workspace 中完成任务，不向 Agent 泄漏答案。
5. 编写 `evaluate(workspace, task_dir)`，返回非空检查列表。用 `bench.checks.check` 创建 goal/constraint 检查，至少有一个 goal；全部通过才算完成。
6. 多解题检查性质和约束，接受不同合法解。缺失、损坏的输出应正常判失败，不能导致验收器崩溃。

保护输入时，从可信的 `task_dir/input` 核对。每项检查含唯一 id、布尔 passed、goal/constraint 类型 kind 和说明 message。可复用 `bench.checks.output_json` 安全读取候选 JSON，使用 `inputs_unchanged` 核对只读资源。

浏览器/API 新题改变接口时，由 D 同步扩展 `bench/server.py`，或提供任务目录下的独立 `service.py`。独立服务接收 `--workspace`、`--port`、`--port-file`，只监听 127.0.0.1，并将实际地址写为 port-file 中的 `{"base_url": "http://127.0.0.1:端口"}`。业务状态在本次 workspace 中独立保存，服务代码不提供给解题 Agent。

需要手工调试本地服务时，在一个终端启动，另一个终端完成操作与验收：

```powershell
python -m bench prepare browser-001
python -m bench serve YOUR_RUN_ID --port 8765
# 操作后执行 python -m bench evaluate YOUR_RUN_ID；Ctrl+C 关闭服务
```

## 4. 先验证参考解和验收器

```powershell
python -m bench validate
python -m bench reference data-002
```

validate 检查结构和元数据；reference 真实执行参考解与验收器，输出 run_id 并保存到 runs/。参考解通过是可解性检查，**不是模型基线结果**。

还须验证独立正确解，以及空输出、遗漏目标、错误关联、约束冲突和保护数据破坏等反例；多解题至少再接受另一种正确解。自动回归可放在独立的 `tests/test_data_002.py`，不能放进 Agent 可见的 input。

手动构造反例时，使用新运行目录，保留正确解和错误解两份记录：

```powershell
python -m bench prepare data-002
# 在命令打印的 workspace 中构造候选输出
python -m bench evaluate YOUR_RUN_ID
```

查看 result.json：`checker_status=ok` 且 `checker_success=false` 表示候选结果被正常拒绝；`checker_status=error` 表示验收器异常，需要修复。

## 5. 全组统一采用什么 Agent

统一使用 **DeepSeek Harness（dsh）0.3.0-rc.1 + DeepSeek 官方 API Flash**。共享配置为 [experiments/dsh-flash.json](experiments/dsh-flash.json)，适配器为 [examples/dsh_adapter.py](examples/dsh_adapter.py)。

模型标识 `deepseek-flash` 按当前官方说明对应 **DeepSeek-V4.1-Flash-1017**；原始 V4 Flash 已退役，旧标识会转到现行 Flash，报告需写实际版本，见 [官方说明](https://api-docs.deepseek.com/quick_start/pricing/)。全组统一使用 600 秒预算、high 推理强度和规定工具权限；temperature/seed 的 null 表示未覆盖框架或服务默认值，不表示温度为 0。

Windows 首次安装需已有 npm、Python、Edge：

```powershell
powershell -ExecutionPolicy Bypass -File tools/setup-dsh.ps1
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

脚本在项目内安装 Node 24.22.3 和锁定的 dsh/Playwright 依赖，不替换系统 Node。编辑本机 `.env`，填写 `DEEPSEEK_API_KEY`；该文件不提交 Git。然后执行：

```powershell
python examples/dsh_adapter.py --config experiments/dsh-flash.json --preflight
```

预检查只检查版本与密钥是否存在，不调用模型；真实运行会调用 API。由 C 统一维护共享配置，组员不自行更换模型、预算或委派设置。

Linux/macOS 安装符合 dsh 要求的 Node（^24.22.3 或 >=26.13.1），在 tools/dsh 目录运行 `npm ci`。浏览器使用已安装的 Edge，或由 C 将 browser_channel 统一改为已安装且受 Playwright 支持的 Chromium channel。Node 运行目录和 node_modules 不提交，package-lock.json 必须保留以锁定依赖。

## 6. 如何用 Agent 验证题目

参考解、反例检查通过后，先做真实接入试跑：

```powershell
python -m bench run-agent data-002 --config experiments/dsh-flash.json --pilot
```

run-agent 自动准备干净 workspace、提供题面、启动必要的本地服务、运行 Agent、保存真实轨迹，再执行验收器。无需另行运行 prepare/serve。

| 题目权限 | Agent 实际使用的工具 |
|---|---|
| filesystem_terminal | dsh 文件、搜索、平台终端 |
| browser_only | 真实 Edge/Playwright 网页观察与操作；仅允许本次网站 |
| api_only | 读取题目文档、调用本次本地业务 API |

查看该 run_id 下的 result.json、最终 workspace、trace/agent.jsonl、trace/dsh.raw.jsonl 和 trace/dsh.stderr.log；浏览器任务还有最终截图。目标和约束全部满足才通过。失败时先排除环境异常、任务歧义和验收器缺陷，再分析 Agent 能力；修订后新建运行复测，保留原记录。

trace/agent.jsonl 由真实 dsh 事件转换，原始事件保留在 data；dsh.raw.jsonl 为原始输出，dsh-home 保存持久会话，大字段被截断时应核对原生记录。harness.jsonl 是框架事件，不能替代 Agent 轨迹。

```powershell
python -m bench report --config experiments/dsh-flash.json --mode pilot --out results/latest
python tools/audit_dsh_runs.py --config experiments/dsh-flash.json --out results/latest
```

环境审计会单独标记已观察到的 dsh 沙箱启动错误。Windows 如遇 `SANDBOX_PREPARATION_FAILED` / ACL 错误，应先修复环境再复测，不能记成模型能力失败；不能用参考解日志替代 Agent 轨迹。

pilot 用于接入和题目验证，不进入默认正式基线统计。当前 dsh 的 workspace-write 主要限制写入，仍允许宿主机读取。C 须验证正式运行环境只开放题面、输入及规定工具，隐藏参考解、验收器和其他运行。出题人自验并冻结题目、运行边界与全组配置确认后，正式实验使用：

```powershell
python -m bench run-agent data-002 --config experiments/dsh-flash.json
python -m bench report --config experiments/dsh-flash.json --out results/latest
```

配置、框架或题目改变会使旧结果过期，须按统一版本重测。每题都需真实实验，不能只保留成功记录。

report 输出逐题 CSV 和 JSON，按相同配置选择最新一次运行并核对任务/框架指纹；`not_run` 表示未测，`stale_task` 表示版本过期，`incomplete`/`incomplete_trace` 表示证据缺失，`checker_error` 表示验收器异常。全部题目证据可用后才生成总体自动验收比例，仍需结合环境审计判断实验是否有效，不能挑选最好的一次冒充单次基线。

## 7. 自验完成、PR 和贡献记录

出题人自行检查题目、正确解和反例。修订完成后，将 task.json 的 status 设为 ready；状态改变也会改变指纹，须针对冻结版本重新验证：

```powershell
python -m bench reference data-002
python -m bench run-agent data-002 --config experiments/dsh-flash.json --pilot
python -m bench archive YOUR_REFERENCE_RUN_ID
python -m bench archive YOUR_AGENT_RUN_ID
```

反例和基线证据也须保留；在自己的贡献记录中写明完成内容、实际运行命令、run_id、发现的问题与复测情况。无需另一位组员审核或填写审核表。

题目 PR 提交自己的题目目录、测试和 contributions/个人文件；公共框架由负责人整合。按实际存在的文件暂存，例如：

```powershell
git add tasks/data/data-002 contributions/B.md
# 如添加了题目测试，再添加 tests/test_data_002.py
git diff --cached --stat
git commit -m 'task(data-002): add validated workflow task'
git push -u origin HEAD
```

每人使用自己的真实 Git 身份；只修改自己负责的题目、测试和贡献记录，公共接口变化先在组内同步。合并冲突时保留有效修改，重新验证受影响题目；不要强制推送覆盖共享 main。组长负责邀请其他成员加入仓库，按组内约定合并 PR。

## 8. Git 提交范围与最终作业

日常仓库管理框架、模板、题目及输入、参考解/验收器、测试、无密钥的共享配置、依赖锁文件和贡献记录。

`.env`、编辑器设置、`.runtime/`、node_modules/、runs/、生成的 results/ 和 evidence/ 归档默认忽略。每人本机保留完整实验，按组内约定单独汇交。`bench archive` 保存工作区、配置、结果、轨迹和哈希清单；用 `python tools/verify_evidence.py` 校验归档。

最终将全部 50 题材料、真实实验、修订复测、PDF 报告及团队贡献打包为“组号_作业三”。Git 忽略的实验材料也必须随作业提供，单独运行 git archive 无法收集这些文件。确需用 Git 分享某份经检查的归档时，按组内约定显式添加该目录，避免批量提交个人运行材料。

## 9. 最终交付与复现检查

- 恰好 50 道题，配额与能力覆盖完整，所有 demo 已完善或替换。
- 每题输入齐全，参考解与合理的正确解可通过，关键反例和边界情况经过检查。
- 每位出题人完成自己的真实 Agent 验证，保留失败、环境异常、修订和复测，不编造模型结果。
- 用统一配置完成正式实验，记录模型实际版本、框架/依赖版本、操作系统、工具权限、预算、运行次数和 Git 提交号。
- 完整 workspace、配置、逐项验收、Agent 轨迹已归档，哈希可核对；从干净 clone 能复现自己负责的题目。
- 报告采用摘要、引言、相关工作、构建方法、实验设置、结果与分析、局限、结论、参考文献及附录的论文结构，至少分析 3 个有真实轨迹的案例，并导出 PDF。
- 贡献记录真实完整，最终包包含被 Git 忽略的必要实验材料，并命名为“组号_作业三”。

最后运行 `python -m bench validate --submission` 做结构预检。该命令检查 50 题、配额、ready 状态和必要材料，不证明实际实验已完成；当前 demo 阶段预期不能通过。

目录职责：bench/ 为框架，tasks/ 为题目，templates/ 为新题模板，experiments/ 为共享配置，examples/ 和 tools/ 为 Agent 适配及安装工具，tests/ 为回归检查，contributions/ 为个人贡献，docs/task_plan.csv 为题号分工。其他运行材料在本机保存，日常不随框架提交。
