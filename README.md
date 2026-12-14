# VerifyFlow-50：四人协作 Benchmark Demo

研究主题：**多约束工作流中 Agent 的可靠执行与结果验证**。

这是课程项目的出题与评测起点，包含八类各一道可运行示例，共8道 `demo`，以及扩展到50道的分工表。
示例主要演示资源组织、参考解、验证器和实验记录，不代表已经完成50题，也尚未运行课程模型基线。

## 五分钟开始

使用 Python 3.11+、Git。核心工具无第三方依赖；Windows PowerShell、Linux、macOS 均可运行。

```powershell
cd D:\project\verifyflow-bench
python --version
python -m bench list
python -m bench validate
python -m bench reference --all
python -m unittest discover -s tests -v
```

`reference --all` 会真实执行各题参考解和验证器，并将运行材料保存到 `runs/`。
预期参考解通过8/8；此数字是参考解验收结果，**不是模型成功率**。
运行记录使用 UTC 时间；成员在中国可按 UTC+8 解读。

## 分工与题目数量

| 成员 | 类别及最终配额 | 交叉审核人 | 公共模块 |
|---|---|---|---|
| A | code 7题；environment 6题 | D | 研究问题、相关工作、报告统稿 |
| B | data 7题；database 6题 | A | 数据规范、资源和题目质量 |
| C | documents 6题；planning 6题 | B | 评测框架、指标和复现流程 |
| D | browser 6题；api 6题 | C | 本地业务系统、实验汇总 |

占位成员名可在 `TEAM.md` 中替换。`docs/task_plan.csv` 列出了全部50个计划题号。
每类001是现有demo；经实质完善、审核和基线验证后可计入最终题目，或由该成员替换。

## 新建一道题

例如B准备构建第二道数据题：

```powershell
python -m bench new data data-002
```

随后编辑 `tasks/data/data-002/` 下的：

```text
task.json             # 类别、负责人、审核人、状态、权限和能力标签
PROMPT.md             # Agent可见的题面
input/                # Agent可见的必要输入，prepare时复制内容
reference/solve.py    # 出题人的可执行参考解；不提供给解题Agent
verify.py             # 独立验收函数；不提供给解题Agent
```

模板参考解尚未实现，验证器默认拒绝。完成后运行：

```powershell
python -m bench validate
python -m bench reference data-002
```

请同时测试几个错误结果。具体步骤见 [出题指南](docs/TASK_AUTHORING.md)。
新建题目不会覆盖已有目录；`reference --all` 包括draft，未完成的参考解会报错。

## 手动解题与验收

```powershell
python -m bench prepare planning-001
```

命令打印 `run_id`、独立 `workspace` 和 `prompt.md` 路径。只在该workspace中完成任务，再运行：

```powershell
# 替换为prepare实际打印的run_id
python -m bench evaluate YOUR_RUN_ID
```

网页与API题先在一个终端启动本地服务：

```powershell
python -m bench prepare browser-001
python -m bench serve YOUR_RUN_ID --port 8765
```

在浏览器打开命令打印的地址。操作后用另一个终端执行evaluate；Ctrl+C关闭服务。
网页参考脚本通过业务API构造正确后台状态，用于验证验收器；它不构成浏览器操作轨迹。
网页参考操作步骤也写在该题 `reference/solve.py` 的文档字符串中。

## 接入真实课程Agent

复制 `experiments/baseline.example.json` 为 `experiments/team-baseline.json`，填写课程模型、精确版本、
实际框架、权限、预算及启动命令，并接好 `examples/agent_adapter.py`。
尚未确定的课程配置保留待办，示例配置会被主动拒绝执行。

```powershell
python -m bench run-agent data-001 --config experiments/team-baseline.json
python -m bench report --config experiments/team-baseline.json --out results/latest
```

框架支持外部Agent命令，自动传入题面、workspace、轨迹路径和本地服务URL。
浏览器/API题会自动启动并关闭服务。框架保存配置、题目指纹、退出状态、stdout/stderr和验收结果。
适配器必须保存真实可观察的Agent事件；不能用参考解执行记录代替模型实验。
详见 [实验与日志规范](docs/EXPERIMENTS.md)。

## Git协作与证据同步

此项目可以作为独立Git仓库使用。首次远程建仓、成员clone、分支、PR和冲突处理见
[Git协作指南](docs/GIT_WORKFLOW.md)。远程仓库为 https://github.com/xianyu925/benchmark_hw 。

`runs/` 默认不提交Git。需要分享某次完成的实验时：

```powershell
python -m bench archive YOUR_RUN_ID
git add evidence/YOUR_RUN_ID
```

该命令归档最终workspace、配置、结果和日志，并生成文件哈希清单；不会覆盖已有归档。
report同时读取本地runs和共享evidence，按相同配置与当前题目版本汇总。

## 目录

```text
bench/          CLI、验证器执行器、本地网页/API服务
tasks/          八类题目；每题独立输入、参考解和验收器
templates/      新题模板与交叉审核记录模板
experiments/    基线配置模板，实际配置由团队确认
examples/       课程Agent适配器接口骨架
tests/          参考解、错误结果与框架集成检查
docs/           出题、实验、Git、报告和交付指南
contributions/  每位成员独立的实际贡献记录
reviews/        每题交叉审核记录
evidence/       显式归档的实验材料，可用Git共享
runs/           本机运行目录，Git忽略
results/        汇总结果及说明
```

最终提交前运行 `python -m bench validate --submission`：检查恰好50题、ready状态及审核记录。
该命令只是结构预检，仍须按 [最终交付清单](docs/DELIVERY_CHECKLIST.md) 检查真实实验、PDF报告和研究质量。

## 运行边界

本工具提供独立目录、子进程执行和证据记录；操作系统级的文件/网络隔离由课程Agent框架或容器实施。
只给解题Agent开放准备后的题面、输入和规定的工具，不向其开放本仓库的参考解、验证器或评测状态文件。
browser/api两类的服务及校验逻辑目前针对001示例；新题改变业务接口时，需要同步扩展`bench/server.py`
或接入自己的服务启动逻辑。服务运行期间不要同时手工启动第二个服务访问同一workspace。
