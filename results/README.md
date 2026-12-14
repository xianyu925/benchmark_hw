# 实验结果（本机生成）

结果文件默认由 Git 忽略，本目录只跟踪此说明。每位组员使用统一的 experiments/dsh-flash.json 自行验证自己负责的题目，保留全部尝试并如实记录。

试跑汇总：python -m bench report --config experiments/dsh-flash.json --mode pilot --out results/latest
环境自查：python tools/audit_dsh_runs.py --config experiments/dsh-flash.json --out results/latest
正式基线汇总：python -m bench report --config experiments/dsh-flash.json --out results/latest

pilot、reference、manual 不能当成正式 baseline；验收通过率也不能代替对环境、轨迹和实验有效性的核查。具体步骤见项目 README。

组内按约定单独汇交结果与归档，最终作业需包含全部 50 题的真实记录；不要只提交本目录中的汇总数字。
