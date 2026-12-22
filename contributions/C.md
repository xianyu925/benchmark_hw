# 成员 C 交付记录

方丁龙 · 241880393 · vincent123421

2026-12-22 在本地分支 `work/member-c` 完成。使用 Codex 辅助出题、实现、运行与整理证据。实验对象为 DeepSeek Harness。未推送远端。

## 本次结果

文档题与规划题各 6 道，均为 ready。每题一次真实试跑、一次独立正式运行，两阶段分别通过 12/12。正式运行共 **166 项检查通过**，单题耗时中位数 **20.76 秒**，共 33 次终端调用。全部正式运行进程退出码 0，无超时，验收器状态均为 ok。单次结果只描述本配置下这 12 个固定输入，无法估计重复运行的波动。

| 题号 | 题名 | 正式检查 | 秒 | 调用 | 事件 |
|---|---|---:|---:|---:|---:|
| [documents-001](../tasks/documents/documents-001/PROMPT.md) | 复核跨版本设备借用及特批撤销 | 26/26 | 22.466 | 2 | 18 |
| [documents-002](../tasks/documents/documents-002/PROMPT.md) | 合并多轮评审纪要中的未结行动项 | 14/14 | 20.124 | 2 | 18 |
| [documents-003](../tasks/documents/documents-003/PROMPT.md) | 核算外勤票据与每日剩余额度 | 22/22 | 18.876 | 2 | 18 |
| [documents-004](../tasks/documents/documents-004/PROMPT.md) | 编制档案到期和冻结处置清单 | 16/16 | 19.35 | 2 | 18 |
| [documents-005](../tasks/documents/documents-005/PROMPT.md) | 按采购补遗复核分包报价 | 14/14 | 19.921 | 3 | 20 |
| [documents-006](../tasks/documents/documents-006/PROMPT.md) | 复算服务台首次响应时效 | 23/23 | 24.827 | 3 | 20 |
| [planning-001](../tasks/planning/planning-001/PROMPT.md) | 安排双设备实验、清洗与复核 | 6/6 | 21.279 | 2 | 18 |
| [planning-002](../tasks/planning/planning-002/PROMPT.md) | 规划单车取送与限时返站 | 7/7 | 16.829 | 2 | 18 |
| [planning-003](../tasks/planning/planning-003/PROMPT.md) | 安排跨日值守与技能覆盖 | 7/7 | 28.452 | 4 | 28 |
| [planning-004](../tasks/planning/planning-004/PROMPT.md) | 按冷链与隔离条件分箱发货 | 13/13 | 20.233 | 2 | 18 |
| [planning-005](../tasks/planning/planning-005/PROMPT.md) | 制定分批上线与回滚预留计划 | 9/9 | 22.713 | 3 | 23 |
| [planning-006](../tasks/planning/planning-006/PROMPT.md) | 安排展馆备货与跨日补货 | 9/9 | 30.054 | 6 | 39 |

## 工作与修订

- `fd6ecb1` 冻结 12 道题、独立验收器、测试用例与 Docker 隔离配置。文档 001 从仅有新规的 4 条记录扩展至 12 条，新增旧规、生效日、撤销和不追溯。规划 001 从 4 项扩展到 8 项，引入房间关闭、双设备维护、独立时窗和多段依赖。其余题均新建。文档题使用独立标注核对固定输入，规划题按约束评定，另验不同可行解。
- 补货题早期参考运行 `20261222T025828-planning-006-fa395b3f` 因验收器误取 `day+` 触发 KeyError，改为 `day` 后在 `20261222T030056-planning-006-5c07e0e4` 通过。独立样例首次把第 5 日订单提前算入第 6 日，验收器拒绝；按两天提前期重排后通过。早期 14 份参考记录单独保留，提交号为当时的基线，含未提交的开发内容，不计入冻结版本结果。
- `404b804` 补齐批处理、归档与逐项复核工具。用干净本地克隆复跑结构检查、C 组测试和 36 次离线验证，全部符合预期。12 份参考解、12 份独立正确解通过，12 份反例正常拒绝。测试还覆盖缺项、重复、类型错误、输入破坏等场景。
- 全量回归 162 项通过。`bench validate` 通过。全组 `validate --submission` 返回 1，当前分支有 29/50 题，data、database、browser、api 各只有一道 demo。当前交付只覆盖 C 的职责。

## 三次可追溯的命令失败与恢复

以下均发生在同一次运行内，三次命令退出码为 1，后续调用完成修正。其余命令返回 0。可按下表运行编号查看 `evidence/<run_id>/trace/dsh.raw.jsonl` 的 tool_call 与 tool_result。

1. **planning-004 试跑**。装箱结果已写入，首次自检用 `for i,r in p` 解包字典键，引发 KeyError。下一次改为逐行取 item 和 box，复核重量、体积和费用后通过。
2. **planning-003 正式**。第一次搜索后读取尚未生成的 roster.json 失败。后续枚举得到 5 个可行排班，再写文件并验证。六名成员分别值守 3、3、2、2、2、2 班。
3. **planning-006 正式**。跨命令读取 /tmp/solve.py 失败，因每次命令使用全新容器。改用持久工作区后完成验证，最终费用 57，日末库存为 5、4、4、10、7、3、4。该过程受临时目录不持久影响，复现实验应保持相同运行边界。

## 配置与统计范围

- 主机 Windows-11-10.0.26100-SP0，Python 3.13.3，Node v24.22.3，dsh 0.3.0-rc.1。DeepSeek 官方 API，`deepseek-flash`，仓库配置登记版本 `DeepSeek-V4.1-Flash-1017`，原始事件未独立确认服务端快照。high 推理，单题 600 秒，temperature 和 seed 沿用默认。禁用委派。
- 从共享配置派生 [隔离配置](../experiments/dsh-flash-isolated.json)，保留模型、预算、推理强度，替换原生文件与终端为仅挂载本题工作区的离线 Alpine shell。每次工具调用一个容器，限 50 秒，仅 /work 持久。隔离检查覆盖相邻文件、密钥、Docker 套接字、网络接口及工作区读写。没有改动既有共享配置和框架指纹。
- 隔离配置哈希为 `cbfbb69f2fb7d3acb8855f16bfbbe8e8dd29eccaa6e37b3aeceea3d47eacb7d0`。工具接口及配置哈希与 A 的历史结果不同，**不得直接合并为 50 题统一基线**。组内须统一运行边界后再汇总。不为单次实验挑选最佳结果。
- 包内 [逐项明细](../results/member-c.csv) 含能力标签、检查数、耗时、调用、事件数、退出码、超时、验收和配置哈希。共 60 条冻结记录和 14 条早期开发归档；Git 默认忽略结果目录，请随压缩包交接。

## 运行索引

| 题号 | 试跑 | 正式 |
|---|---|---|
| documents-001 | [20261222T030341-documents-001-e9e76b55](../evidence/20261222T030341-documents-001-e9e76b55/trace/dsh.raw.jsonl) | [20261222T030739-documents-001-daacabb8](../evidence/20261222T030739-documents-001-daacabb8/trace/dsh.raw.jsonl) |
| documents-002 | [20261222T030514-documents-002-bd526970](../evidence/20261222T030514-documents-002-bd526970/trace/dsh.raw.jsonl) | [20261222T030739-documents-002-bf31c18a](../evidence/20261222T030739-documents-002-bf31c18a/trace/dsh.raw.jsonl) |
| documents-003 | [20261222T030514-documents-003-87372152](../evidence/20261222T030514-documents-003-87372152/trace/dsh.raw.jsonl) | [20261222T030739-documents-003-8e32c5fc](../evidence/20261222T030739-documents-003-8e32c5fc/trace/dsh.raw.jsonl) |
| documents-004 | [20261222T030514-documents-004-5c98fbc4](../evidence/20261222T030514-documents-004-5c98fbc4/trace/dsh.raw.jsonl) | [20261222T030739-documents-004-966440f2](../evidence/20261222T030739-documents-004-966440f2/trace/dsh.raw.jsonl) |
| documents-005 | [20261222T030514-documents-005-8bc5c380](../evidence/20261222T030514-documents-005-8bc5c380/trace/dsh.raw.jsonl) | [20261222T030739-documents-005-dc3b8431](../evidence/20261222T030739-documents-005-dc3b8431/trace/dsh.raw.jsonl) |
| documents-006 | [20261222T030515-documents-006-45860ebc](../evidence/20261222T030515-documents-006-45860ebc/trace/dsh.raw.jsonl) | [20261222T030759-documents-006-8385aac3](../evidence/20261222T030759-documents-006-8385aac3/trace/dsh.raw.jsonl) |
| planning-001 | [20261222T030533-planning-001-3722111e](../evidence/20261222T030533-planning-001-3722111e/trace/dsh.raw.jsonl) | [20261222T030800-planning-001-2a6fbfc0](../evidence/20261222T030800-planning-001-2a6fbfc0/trace/dsh.raw.jsonl) |
| planning-002 | [20261222T030534-planning-002-1029fbef](../evidence/20261222T030534-planning-002-1029fbef/trace/dsh.raw.jsonl) | [20261222T030800-planning-002-81b4f00d](../evidence/20261222T030800-planning-002-81b4f00d/trace/dsh.raw.jsonl) |
| planning-003 | [20261222T030534-planning-003-eeaec941](../evidence/20261222T030534-planning-003-eeaec941/trace/dsh.raw.jsonl) | [20261222T030801-planning-003-c9d65059](../evidence/20261222T030801-planning-003-c9d65059/trace/dsh.raw.jsonl) |
| planning-004 | [20261222T030535-planning-004-e86932e2](../evidence/20261222T030535-planning-004-e86932e2/trace/dsh.raw.jsonl) | [20261222T030803-planning-004-e7c21968](../evidence/20261222T030803-planning-004-e7c21968/trace/dsh.raw.jsonl) |
| planning-005 | [20261222T030536-planning-005-3c458623](../evidence/20261222T030536-planning-005-3c458623/trace/dsh.raw.jsonl) | [20261222T030818-planning-005-b8044f16](../evidence/20261222T030818-planning-005-b8044f16/trace/dsh.raw.jsonl) |
| planning-006 | [20261222T030547-planning-006-6fe1f2c8](../evidence/20261222T030547-planning-006-6fe1f2c8/trace/dsh.raw.jsonl) | [20261222T030822-planning-006-2daeb350](../evidence/20261222T030822-planning-006-2daeb350/trace/dsh.raw.jsonl) |

| 题号 | 参考解 | 独立解 | 反例 |
|---|---|---|---|
| documents-001 | [20261222T030835-documents-001-435e92ff](../evidence/20261222T030835-documents-001-435e92ff/result.json) | [20261222T030836-documents-001-0f25e5a1](../evidence/20261222T030836-documents-001-0f25e5a1/result.json) | [20261222T030837-documents-001-ef6c19fb](../evidence/20261222T030837-documents-001-ef6c19fb/result.json) |
| documents-002 | [20261222T030837-documents-002-3e0dcb20](../evidence/20261222T030837-documents-002-3e0dcb20/result.json) | [20261222T030838-documents-002-7648679b](../evidence/20261222T030838-documents-002-7648679b/result.json) | [20261222T030838-documents-002-5b1358a7](../evidence/20261222T030838-documents-002-5b1358a7/result.json) |
| documents-003 | [20261222T030838-documents-003-f779a806](../evidence/20261222T030838-documents-003-f779a806/result.json) | [20261222T030839-documents-003-cdea7889](../evidence/20261222T030839-documents-003-cdea7889/result.json) | [20261222T030840-documents-003-140b75b8](../evidence/20261222T030840-documents-003-140b75b8/result.json) |
| documents-004 | [20261222T030840-documents-004-b8362e23](../evidence/20261222T030840-documents-004-b8362e23/result.json) | [20261222T030841-documents-004-ec5c4e2a](../evidence/20261222T030841-documents-004-ec5c4e2a/result.json) | [20261222T030841-documents-004-c6b58ae8](../evidence/20261222T030841-documents-004-c6b58ae8/result.json) |
| documents-005 | [20261222T030842-documents-005-5acf6514](../evidence/20261222T030842-documents-005-5acf6514/result.json) | [20261222T030842-documents-005-3bc6281f](../evidence/20261222T030842-documents-005-3bc6281f/result.json) | [20261222T030843-documents-005-1e9d46c2](../evidence/20261222T030843-documents-005-1e9d46c2/result.json) |
| documents-006 | [20261222T030843-documents-006-9d20a439](../evidence/20261222T030843-documents-006-9d20a439/result.json) | [20261222T030844-documents-006-699b894f](../evidence/20261222T030844-documents-006-699b894f/result.json) | [20261222T030844-documents-006-5e132a0d](../evidence/20261222T030844-documents-006-5e132a0d/result.json) |
| planning-001 | [20261222T030845-planning-001-75bf0451](../evidence/20261222T030845-planning-001-75bf0451/result.json) | [20261222T030846-planning-001-adc4fdb6](../evidence/20261222T030846-planning-001-adc4fdb6/result.json) | [20261222T030846-planning-001-ac9e9cab](../evidence/20261222T030846-planning-001-ac9e9cab/result.json) |
| planning-002 | [20261222T030846-planning-002-994395a7](../evidence/20261222T030846-planning-002-994395a7/result.json) | [20261222T030847-planning-002-abbd70be](../evidence/20261222T030847-planning-002-abbd70be/result.json) | [20261222T030847-planning-002-544809ab](../evidence/20261222T030847-planning-002-544809ab/result.json) |
| planning-003 | [20261222T030848-planning-003-1a0e6a67](../evidence/20261222T030848-planning-003-1a0e6a67/result.json) | [20261222T030848-planning-003-a36f7eac](../evidence/20261222T030848-planning-003-a36f7eac/result.json) | [20261222T030849-planning-003-400bb879](../evidence/20261222T030849-planning-003-400bb879/result.json) |
| planning-004 | [20261222T030849-planning-004-15c0c0c5](../evidence/20261222T030849-planning-004-15c0c0c5/result.json) | [20261222T030850-planning-004-83fa9ff9](../evidence/20261222T030850-planning-004-83fa9ff9/result.json) | [20261222T030850-planning-004-b1726d94](../evidence/20261222T030850-planning-004-b1726d94/result.json) |
| planning-005 | [20261222T030851-planning-005-65c42a6f](../evidence/20261222T030851-planning-005-65c42a6f/result.json) | [20261222T030852-planning-005-a00d0692](../evidence/20261222T030852-planning-005-a00d0692/result.json) | [20261222T030852-planning-005-edfdc38d](../evidence/20261222T030852-planning-005-edfdc38d/result.json) |
| planning-006 | [20261222T030852-planning-006-d2eb4c80](../evidence/20261222T030852-planning-006-d2eb4c80/result.json) | [20261222T030853-planning-006-189e0bc3](../evidence/20261222T030853-planning-006-189e0bc3/result.json) | [20261222T030853-planning-006-6151d98c](../evidence/20261222T030853-planning-006-6151d98c/result.json) |

## 复现

在仓库根目录执行。查验随包证据只需 Python 3.11 以上，不需要密钥。下面命令按 Windows Python 启动器编写。运行报告脚本会重建统计表。

```powershell
py -3.13 -B -m bench validate
py -3.13 -B -m unittest discover -s tests -v
py -3.13 -B tools/verify_evidence.py
py -3.13 -B tools/report_member_c.py
```

在干净克隆重新生成参考、独立解和反例，执行 `py -3.13 -B tools/check_member_c.py`。该命令更新 results/c-offline/index.json，查验原包时无需执行。

真实实验使用本机 Docker Desktop 的 Linux 容器。先按 README 安装项目内依赖，在未跟踪的 .env 填写本机密钥。以下预检不调用模型。镜像固定为 AMD64 的 Python 3.13.18 Alpine，镜像清单与配置 ID 分别用于拉取和本地执行。本次通过 Docker Hub 镜像清单下载并校验各层后导入。

```powershell
powershell -ExecutionPolicy Bypass -File tools/setup-dsh.ps1
docker pull --platform linux/amd64 python@sha256:8f4d8ec8d5b2dfa4e337d6d8daf296a1f71203635ba2a1986873e3f617ec8391
.runtime/node/node_modules/node/bin/node.exe tools/dsh/isolation/check.mjs
py -3.13 examples/dsh_adapter.py --config experiments/dsh-flash.json --preflight
```

以下命令涉及 API 费用，仅在新克隆按需复现。本次先单独试跑 documents-001，再由批处理跳过已运行题目。批处理会对照 runs 和 evidence，不自动重试已有记录。最后的汇总会调用 bench report 的两种模式和 audit_dsh_runs。

```powershell
py -3.13 -B -m bench run-agent documents-001 --config experiments/dsh-flash-isolated.json --pilot
py -3.13 -B -u tools/run_member_c.py pilot --workers 5
py -3.13 -B -u tools/run_member_c.py baseline --workers 5
py -3.13 -B tools/report_member_c.py
py -3.13 -B tools/verify_evidence.py
```
