# 四人Git协作

## 组长首次设置

创建GitHub/GitLab/Gitee空仓库，避免同时自动生成另一份README。
本地仓库已有main初始提交；把下方URL替换为实际仓库地址后执行：

```powershell
cd D:\project\verifyflow-bench
git remote add origin "https://github.com/YOUR_TEAM/verifyflow-bench.git"
git push -u origin main
```

邀请其他三位成员加入。现有demo没有绑定远程地址或自动推送。
如果origin已经存在，先`git remote -v`确认，再由组长按实际地址设置。

## 其他成员首次获取

```powershell
cd D:\project
git clone "https://github.com/YOUR_TEAM/verifyflow-bench.git"
cd verifyflow-bench
python -m bench validate
python -m bench reference --all
```

每人本地Git姓名和邮箱使用自己的真实提交身份，不共用组长账号。
仓库通过.gitattributes保留文件原始字节，避免Git自动换行转换改变任务指纹与归档哈希。

## 每道题使用独立分支

以下以A构建code-002为例，确认当前修改已提交后开始：

```powershell
git switch main
git pull --ff-only
git switch -c task/a-code-002
python -m bench new code code-002
# 编辑题面、输入、参考解和验证器
python -m bench validate
python -m bench reference code-002
git add tasks/code/code-002 contributions/A.md
git commit -m "task(code-002): add cross-file constraint task"
git push -u origin HEAD
```

在远程平台发起PR，按A←D、B←A、C←B、D←C安排审核。
审核人检出分支后从干净输入复核，并填写reviews/code-002.json。
发现问题通过新提交修订，保留讨论、失败运行和复测记录。通过后合并main。

## 公共文件减少冲突

- A整合README、TEAM和报告主线；B维护task_plan.csv和数据规范。
- C维护bench/cli.py、checks.py、checker_runner.py；D维护server.py和业务服务。
- 每人主要修改自己的题目目录和contributions/个人文件；公共接口变化先在组内说明。
- 实验输出由archive显式转入evidence；不要把整个runs加入Git。

合并出现冲突时保留双方有效修改，重新跑受影响题目的参考解与验证器。
不使用强制推送覆盖共享main，不通过删除别人的题目解决冲突。

## 题目PR检查内容

题目目标和能力标签、输入是否齐全、参考解真实通过、错误解能否被拒绝、
有没有修改其他类别资源、审核记录位置、基线与轨迹状态。
未做的模型实验明确写“未运行”；后续实验可用独立PR补充。

每次汇总实验记录当前`git rev-parse HEAD`；最终提交前统一打一个提交标签，便于还原对应题目和脚本。
