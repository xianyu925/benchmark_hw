# 出题与交叉审核指南

## 一道题的完成流程

1. 从`docs/task_plan.csv`领取题号，建立任务分支；001示例也需实质完善后再考虑正式提交。
2. `python -m bench new data data-002`生成模板，填写题面、输入、参考解和verify.py。
3. 人工完成一次参考解，确认材料充分、目标清楚、环境可启动；题目不能依赖不可提供的账户或资源。
4. 跑`validate`和对应`reference`；将错误结果送入验收器，检查误判。
5. 审核人从干净的输入独立复核，填写`reviews/题号.json`，记录发现的问题与修订依据。
6. 将题目改为ready，冻结内容后重新做参考解检查，并按统一课程配置运行最终基线。
7. 归档必要证据，更新审核记录及个人贡献文件，再提交PR。

状态：`draft`为开发中，`reviewed`为完成内容审核，`ready`为已冻结可开展最终实验；`demo`为教学示例。
ready不自动证明实验完成；最终还须检查全部基线和交付材料。
任务指纹包括task.json、题面、输入、参考解和验证器；冻结后修改其中任一文件都需要新运行。
review记录在题目目录外，补充审核证据不会改变任务指纹。

## 八类边界

| 类别 | 核心交付物 | 重点约束 |
|---|---|---|
| code | 仓库中的代码修改 | 修复目标行为，保留兼容性 |
| environment | 已修复的运行配置 | 保持业务代码和数据不变 |
| data | 新的清洗文件与对账结果 | 源数据只读，关联及精度正确 |
| database | 已迁移数据库及脚本 | 历史数据、外键、唯一约束保持 |
| documents | 结构化判断和证据ID | 版本、优先级和适用范围正确 |
| planning | 满足约束的排程 | 资源冲突、时间窗、前置依赖 |
| browser | 经网页操作后的业务状态 | 目标记录正确，无误改 |
| api | 经工具调用后的业务状态 | 调用依赖、恢复、幂等与守恒 |

任务类型按主要交付物区分；Agent选择Python或SQL等工具不改变题目类型。
同类题应在依赖结构、规则组合或工作流上有实际区别，避免仅更换名称和数值。

## 元数据约定

- id与目录对应，如`tasks/planning/planning-002/task.json`。
- owner与reviewer必须不同；初始映射见README，可替换为实际姓名或Git用户名。
- capabilities选用真实涉及的能力，如information_integration、dependency_planning、constraint_following、state_preservation、exception_recovery、execution_verification。
- tool_profile使用filesystem_terminal、browser_only或api_only；权限必须由运行框架落实。
- agent_budget_seconds为任务默认预算，正式基线以共享实验配置的预算覆盖，避免配置不一致。
- 类别、题号、负责人信息同步到task_plan.csv；实际成员信息维护在TEAM.md。

## 验证器接口

```python
from bench.checks import check, output_json

def evaluate(workspace, task_dir):
    actual = output_json(workspace / "answer.json")
    return [
        check("required_goal", actual is not None, "目标产物存在且可解析"),
        check("important_constraint", False, "替换为真实约束检查", "constraint"),
    ]
```

`workspace`是已执行后的独立工作目录；`task_dir/input`是可信的初始资源。
返回非空检查数组，每项包含唯一id、布尔passed、goal/constraint类型和message；至少一个goal。
所有检查通过才视为验收通过。异常、超时和损坏的验证器记为checker_error，不混入普通模型失败。
文件缺失或格式不正确属于解题结果错误，应返回失败检查，不应让验证器崩溃。

先从题面列出目标与约束，再逐项写检查。多解任务检查性质和约束，不匹配唯一参考答案。
对排序、数值精度、空值、时间区间和重复记录有要求时，应明确写进题面。
输入只读时从task_dir/input核对；避免使用Agent可以改写的答案或日志作为唯一可信依据。

## 最小验收器自查

- 参考解和至少一个独立正确解可通过；多解题至少检查一种不同的正确解。
- 空结果、遗漏目标、错误关联和明确违反关键约束的结果应被拒绝。
- 保留正确目标输出但破坏受保护数据，应被拒绝。
- 隐藏测试不要求题面未声明的功能或特定实现细节。
- 浏览器/API的最终状态验证与工具权限审核分别记录；后端参考脚本不能代替浏览器基线。

可参考tests/test_demo.py中的性质检查与反例；参考解、验证器和交叉审核共同提供可靠性证据。
出题动机、分类方法和案例分析集中写入报告，不要求每题重复撰写研究说明。

## 扩展服务

browser-001提供筛选、分页、跨页选择和批量更新；api-001提供查询、幂等创建、固定故障和确认。
每次prepare复制新的state.json；自动运行使用随机空闲端口，服务只监听127.0.0.1。
新任务可以复用这些业务接口、扩展bench/server.py，或提供题目目录内独立service.py。
独立服务须接受`--workspace`、`--port`、`--port-file`，监听127.0.0.1，并将实际base_url写到port-file。
服务实现属于评测环境，不应交给解题Agent修改。扩展接口时应增加对应集成检查。
