# 成员 C 加强版试跑结果

2026-12-22 · 方丁龙 · 241880393 · vincent123421

**加强版 12 题全部通过。** 文档题 6/6，规划题 6/6。用归档中的工作区重新验收，第一阶段 166 项、第二阶段 129 项，共 295 项全部通过。12 份结果均有完整模型轨迹，未超时，进程正常退出。原版与加强版各题只有一次试跑，未做重复采样。

## 哪些变化最明显

| 同配置试跑 | 原版 | 加强版 |
|---|---:|---:|
| 整题通过 | 12/12 | 12/12 |
| 每题耗时中位数 | 18.66 秒 | 71.04 秒 |
| 工具调用总数 | 28 | 64 |
| 文档题工具调用 | 13 | 18 |
| 规划题工具调用 | 15 | 46 |
| 终端命令非零退出 | 1 | 5 |

规划题贡献了新增 36 次工具调用中的 31 次。加强版要求同时交付原任务和追加任务，因此耗时与调用数反映了额外工作量。运行时长还受并发、网络和服务响应影响。两轮通过率相同，单次试跑不足以证明两版的真实失败率相同。

## 逐题复核

每行对应一次加强版试跑，点击题号可打开验收结果。检查列为第一阶段与第二阶段分别通过的项数。表中秒数为适配器进程的运行时间。

| 题号 | 加强版任务 | 检查 | 原版秒数 | 加强版秒数 | 工具调用 | 非零退出 |
|---|---|---:|---:|---:|---:|---:|
| [documents-001](../evidence/20261222T074326-documents-001-a4d92d03/result.json) | 追溯授权修订与占用冲突 | 26 + 13 | 51.31 | 78.42 | 2 | 0 |
| [documents-002](../evidence/20261222T074326-documents-002-27e782e5/result.json) | 撤销历史决议并反查字段来源 | 14 + 5 | 17.92 | 62.16 | 2 | 0 |
| [documents-003](../evidence/20261222T074326-documents-003-3ebaea4a/result.json) | 重放冲销并追缴跨人重复报销 | 22 + 11 | 19.26 | 67.02 | 2 | 0 |
| [documents-004](../evidence/20261222T074326-documents-004-fdbf0dac/result.json) | 推算跨项目关联档案最早销毁日 | 16 + 8 | 17.70 | 81.49 | 4 | 0 |
| [documents-005](../evidence/20261222T074326-documents-005-26288e42/result.json) | 在供应商限额和联采折扣下重新定标 | 14 + 5 | 18.06 | 106.64 | 5 | 0 |
| [documents-006](../evidence/20261222T074430-documents-006-b1a30bdc/result.json) | 重建升级后服务时钟与超时窗口 | 23 + 8 | 20.80 | 60.60 | 3 | 0 |
| [planning-001](../evidence/20261222T074434-planning-001-b310e4bf/result.json) | 优化四人实验的完工时间和场地费 | 6 + 10 | 22.43 | 76.26 | 11 | 1 |
| [planning-002](../evidence/20261222T074446-planning-002-d62ee8a6/result.json) | 优化十二站取送与载货里程 | 7 + 11 | 13.01 | 66.61 | 9 | 2 |
| [planning-003](../evidence/20261222T074449-planning-003-ee171932/result.json) | 平衡夜班人数与组长负担 | 7 + 11 | 16.04 | 75.05 | 9 | 0 |
| [planning-004](../evidence/20261222T074514-planning-004-32037588/result.json) | 优化冷链装箱费用和冷箱占用 | 13 + 19 | 20.16 | 77.17 | 7 | 1 |
| [planning-005](../evidence/20261222T074531-planning-005-dab514e7/result.json) | 优化多批次上线峰值与累计等待 | 9 + 15 | 16.37 | 44.83 | 5 | 1 |
| [planning-006](../evidence/20261222T074552-planning-006-fd909430/result.json) | 优化四周补货现金流与仓储压力 | 9 + 13 | 22.58 | 65.71 | 5 | 0 |

## 哪些地方发生了错误

四道规划题出现过共五次非零命令退出，均在同一轮内恢复，没有重跑整题。以下仅按工具输入、输出和最终文件记录。

- **planning-001** 的自检脚本检查计划格式与条目数时触发断言。模型随后继续校验，最终提交通过。
- **planning-002** 先因导入脚本缺少命令行参数报错，随后因整数覆盖读取函数而报错。两次错误后成功提交最优路线和计数。
- **planning-004** 尝试读取前一次命令中的 /tmp/count.py 失败。每条命令使用独立容器，只有 /work 持久。模型把脚本改放工作区后完成计算。这一错误与运行环境有关。
- **planning-005** 初次搜索时访问批次数组越界。重写脚本后再次计算并独立核对。

## 版本和证据

- 提交 cebf4f6，题目版本 2f8fa38，状态 draft。本轮仅进行 pilot。未运行正式 baseline，未对题面或验收器进行事后修改。
- 模型为 DeepSeek 官方 API 的 deepseek-flash。配置标注 DeepSeek-V4.1-Flash-1017，服务端快照未经原始事件独立确认。使用 dsh 0.3.0-rc.1、high 推理、600 秒预算、最多 5 个任务同时运行。工具每次使用独立的离线容器。
- 两轮配置哈希一致，均为 cbfbb69f2fb7d3acb8855f16bfbbe8e8dd29eccaa6e37b3aeceea3d47eacb7d0。比较使用原版 pilot。原版归档保留在原项目。
- [逐题比较 CSV](../results/c-pilot/comparison.csv) 列出两版运行编号。根据加强版编号，在 evidence 目录下查阅 run.json、result.json、workspace 和 trace/dsh.raw.jsonl。12 份试跑与 36 份离线记录均已通过归档哈希检查。
- [环境审计](../results/c-audit/environment_audit.csv) 未发现沙箱启动错误。[试跑汇总](../results/c-pilot/summary.json) 覆盖本地分支 29 题，另外 17 题不在本轮范围内。结论仅限 C 的 12 道题。

### 离线复核

在仓库根目录执行以下命令，无需密钥。

~~~powershell
py -3.13 -B tools/verify_evidence.py
py -3.13 -B -m bench report --config experiments/dsh-flash-isolated.json --mode pilot --out results/c-pilot
py -3.13 -B tools/audit_dsh_runs.py --config experiments/dsh-flash-isolated.json --out results/c-audit
~~~

试跑时使用了 py -3.13 -B -u tools/run_member_c.py pilot --workers 5。该命令在有记录时跳过已尝试的题目，在没有记录时会产生 API 费用。
