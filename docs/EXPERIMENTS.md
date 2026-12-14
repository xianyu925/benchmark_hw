# 实验配置、结果和轨迹

## 配置原则

实际模型及版本以课程通知为准，本项目不预填替代模型，也不包含虚构的课程基线。
统一框架版本、提示设置、工具权限和预算；同一配置写入experiments/team-baseline.json并由全组使用。
环境变量承载密钥，配置文件只记录可公开的实验设置。
requirements.txt仅表示本demo无第三方依赖；实际Agent依赖及浏览器版本需另行锁定并提交安装步骤。

配置command是参数数组，使用shell=False执行；每个参数单独写，路径含空格也无需内嵌引号。
支持占位符`{python}`、`{workspace}`、`{prompt}`、`{trace}`、`{base_url}`、`{task_id}`。
同时提供环境变量BENCH_WORKSPACE、BENCH_PROMPT、BENCH_TRACE、BENCH_BASE_URL、BENCH_TASK_ID、BENCH_TOOL_PROFILE、BENCH_PUBLIC_TASK。
普通任务base_url为空；浏览器/API任务自动启动服务。无需让Agent发现端口或猜测资源路径。

请在examples/agent_adapter.py中对接实际框架，或让command直接调用已有的课程Agent启动脚本。
适配器应在Agent正常结束后返回0，并将实际工具调用、结果和公开消息持续写入轨迹文件。
框架限制Agent访问范围为准备好的输入、workspace和指定工具；当前Python harness本身不是安全沙箱。
尤其不要将本仓库、reference、verify.py、服务端state.json及私有评测材料暴露给浏览器/API Agent。

## 轨迹格式

BENCH_TRACE指向JSONL文件，每行至少是含event字符串的JSON对象。
建议记录time、event、tool、arguments、result、message等，具体字段可跟随课程框架。
记录真实可观察事件即可，无需获取模型私有推理过程。
下面仅为格式示例，不能当成实验轨迹提交：

```json
{"event":"tool_call","tool":"read_file","arguments":{"path":"orders.csv"}}
{"event":"tool_result","tool":"read_file","result":"实际工具返回内容"}
```

工具只做基本格式检查；内容是否真实、工具权限是否合规，由课程框架和交叉审核保证。
服务events.jsonl是辅助操作证据，不能替代完整Agent轨迹。

## 每次运行材料

```text
runs/<run_id>/
  workspace/             最终文件与业务状态
  prompt.md              当次可见题面
  public_task.json        可见元数据
  run.json                任务/框架/配置指纹、Git提交、Python/系统版本、预算及执行状态
  result.json             每项检查、checker状态、轨迹状态
  trace/harness.jsonl     框架动作记录，明确标记source=harness
  trace/agent.jsonl       真实Agent事件，由课程适配器写入
  trace/baseline.*.log    Agent进程stdout/stderr
  trace/checker.stderr.log
```

reference模式运行只用于可解性和验收器检查，manual模式用于人工尝试；report仅纳入baseline模式。
按run_id保留每次尝试，失败与复测均不覆盖；不要仅留下成功记录。
同一题重复尝试时，report默认选择同配置的最新一次；正式实验应事先约定重复次数和主统计口径。
若研究多次运行可靠性，应从原始记录另外汇总各次结果，不能把挑选后的最好结果当作单次基线。

## 汇总语义

`python -m bench report --config ... --out results/latest`生成CSV与JSON。
只聚合同配置指纹记录，逐题核对当前任务指纹。

| 状态 | 含义 |
|---|---|
| not_run | 没有同配置基线 |
| stale_task | 执行后任务材料改变，需要重新prepare和运行 |
| incomplete / incomplete_trace | 缺验收结果，或缺有效格式的Agent轨迹 |
| checker_error | 验收器异常，需要修订，不能归因于模型 |
| timed_out / agent_error | 预算耗尽或进程异常，需结合轨迹区分模型与环境问题 |
| passed / failed | 正常完成且有轨迹，验收通过/未通过 |

全部任务有可用记录后才给出总体成功率，否则success_rate为null，避免把未测试当失败。
超时和非零退出计入该配置的一次执行未成功；报告中还应说明具体原因，必要时将环境异常修复后复测。
工具语法上有效的轨迹不等于已完成科学审核；浏览器操作边界等仍需审核记录支持。
每题固定30秒验收预算，参考解固定60秒；实际Agent预算由共享config指定。

## 归档与复核

evaluate后用`python -m bench archive RUN_ID`生成evidence/RUN_ID及文件哈希。
共享目录含workspace，便于独立核验，不只是一个分数表。小型日志可提交Git，大型材料可另行共享并记录位置及哈希。
report可读取evidence中的归档。复核时将该归档复制回runs/RUN_ID，再执行evaluate；已有目录先另行保留，勿覆盖。
题目版本必须与归档匹配；更改题目后请使用新的run，保留旧版代码的Git提交号。
