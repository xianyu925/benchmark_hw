"""Build an offline C development report after running audit_challenge.py."""
import csv
import json
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "results/challenge"
SELECTED = ("planning-002", "planning-004", "planning-005")
LABELS = {
    "budget_exhausted": "到时未通过",
    "accepted_at_timeout": "到时已通过",
    "failed_checks": "交付未通过",
    "passed": "通过",
    "review_environment": "需核查环境",
}


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def stage(row):
    base = ROOT / "tasks/planning" if row["current"] == "True" else DIR / "versions" / row["task_sha256"]
    return (base / row["task_id"] / "PROMPT.md").read_text(encoding="utf8").count("## 第")


def passed(row):
    return row["state"] in ("passed", "accepted_at_timeout")


def main():
    with (DIR / "audit.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    all_runs = [r for r in rows if r["mode"] == "pilot"]
    trials = [r for r in all_runs if r["task_id"] in SELECTED]
    fixed = [r for r in trials if r["current"] == "True"]
    previous = [r for r in all_runs if r["task_id"] not in SELECTED]
    assert len(previous) == 9 and all(passed(r) and r["current"] == "True" for r in previous)
    assert all(any(r["task_id"] == tid for r in fixed) for tid in SELECTED)
    index = read(ROOT / "results/c-offline/index.json")
    lines = ["# 成员 C 挑战版试跑记录", "", "方丁龙 · 241880393 · vincent123421", "", "## 结果", ""]
    sandbox = {r["task"]: r for r in read(DIR / "sandbox.json")}
    fields = ["field_result.json", "joint_result.json", "ring_result.json", "duo_result.json"]

    def describe(r):
        if passed(r):
            return "通过"
        if r["state"] == "review_environment":
            return "待核查"
        names = r["missing_files"].split()
        if names and all(x in fields for x in names):
            return "缺第 " + "、".join(str(3 + fields.index(x)) for x in names) + " 阶段"
        return LABELS[r["state"]]

    lines += [
        "下表按每道题最终版本的两次实际交付统计。原始检查项见下方逐次记录。参考解时间仅含现成代码的执行，不含设计和编写算法的时间。",
        "",
        "| 任务 | 首测 | 同版复测 | 参考解（本机） | 参考解（隔离容器） |",
        "|---|---|---|---:|---:|",
    ]
    for tid in SELECTED:
        matches = [r for r in fixed if r["task_id"] == tid]
        assert len(matches) == 2
        ref = read(ROOT / "evidence" / index[tid]["reference"] / "run.json")
        box = sandbox[tid]
        assert not box["failed"] and box["exit_code"] == 0
        assert all(r["task_sha256"] == box["task_sha256"] == ref["task_sha256"] for r in matches)
        a, b = map(describe, matches)
        seconds = ref["execution"]["elapsed_seconds"]
        lines.append(
            f'| [{tid}](../tasks/planning/{tid}/PROMPT.md) | {a} | {b} | {seconds:.2f} 秒 | {box["elapsed_seconds"]:.2f} 秒 |'
        )
    lines += [
        "",
        "三题的参考解均从公开输入重新计算。另用[容器验证脚本](../tools/verify_challenge_sandbox.py)在与终端工具相同的镜像中逐题执行，单核、512 MB 内存、无网络。每题只运行一条命令，只挂载输入与参考代码，标准答案和验收器均留在容器外。[容器用时和检查数](../results/challenge/sandbox.json)可单独核对。",
        "",
        f"本轮对三题共进行 {len(trials)} 次真实模型试跑，含最终版 {len(fixed)} 次。每次都使用全新工作区。另九道 C 题内容未改，沿用同配置下各一次已通过的试跑，已复核题目和框架哈希。未重新调用模型测试这九道题。",
        "",
        "本轮根据同一模型的表现连续调题，测得的难度可能偏向该模型。这里统计工作区最终文件未通过验收的次数。到时文件已通过的算作交付成功。时间预算含模型响应、工具运行和容器开销，超时不能单独证明算法有误。所有题目仍为 draft，以下记录仅用于开发试跑，不作为正式基线。",
        "",
        "## 各次试跑",
        "",
        "阶段数由当次题面确定。检查器对缺失文件会提前返回，检查条数可能不同。每行链接可打开原始验收记录。",
        "",
        "| 题号 | 阶段数 | 用时（秒） | 交付 | 未通过的检查 | 命令返回 -1 次数 | 运行记录（UTC） |",
        "|---|---:|---:|---|---|---:|---|",
    ]
    for r in trials:
        rid = r["run_id"]
        lines.append(
            f'| {r["task_id"]} | {stage(r)} | {float(r["seconds"]):.2f} | {LABELS[r["state"]]} | {r["failed_checks"] or "无"} | {r["shell_unknown"]} | [{rid}](../evidence/{rid}/result.json) |'
        )
    lines += [
        "",
        "## 为什么保留复测",
        "",
        "在四阶段版本中，005 首次未交联合调度，复测约 385 秒通过。五阶段的 004 虽然进程到时被终止，但 50 项实际检查全部通过。因此表中保留了这次交付成功，并对三题使用统一的六阶段版本进行两次测试。不能把之前的偶发超时与最终版结果混算。",
        "",
        "## 难度如何改变",
        "",
        "1. 保留原始可行方案和第二阶段的两级优化、可行解与最优解计数。",
        "2. 第三阶段分别求解 160 个站点的单环巡检、176 格冷库的托盘覆盖、119 个节点的连通网络。要求输出指标分布、指定档位每个位置的编码频次和三个给定分位的完整方案。仅找到一份解无法通过。",
        "3. 第四阶段把三类小场地放在同一预算下联合调度。排序依赖已读前缀，还要报告抽样方案在检查点的起始排名和可行后缀数。",
        "4. 第五阶段按周期统计联合方案，去掉旋转和反转造成的重复。类别相同的具体方案仍需区分。",
        "5. 第六阶段按类别轮换双班。整表换班可与倒序、平移组合。按最小纯平移周期、相邻换班次数和三种对称标志联合计数。三题共享后几阶段的算法结构，不能把失败当成三个相互独立的能力缺陷。",
        "",
        "## 核验与复现",
        "",
        "使用[项目隔离配置](../experiments/dsh-flash-isolated.json)调用 DeepSeek 官方 deepseek-flash，dsh 0.3.0-rc.1，high 推理，单题预算 600 秒。配置所列服务端版本未独立确认。模型仅能使用工作区终端，单条命令在无网络的容器中执行。工具调用和拒绝记录均保留在轨迹中。部分终端调用返回 -1，表示未拿到正常退出码。实测有容器在命令返回后仍在计算。并发负载、服务延迟和命令超时都可能影响交付，无法把影响逐项分离。",
        "",
        f"[全部 {len(rows)} 份归档的复核表](../results/challenge/audit.csv)列明题目哈希、耗时、判题结果、缺失文件、命令非零退出和不支持的工具请求。shell_unknown 为返回 -1 的命令数，unanswered 为截至结束还没有结果的工具调用数。current 按题目内容哈希判定。同一题可能跨不同 Git 提交而内容不变。[旧题快照](../results/challenge/versions)用于复核历史判题。运行编号对应 evidence 下的目录，含 run.json、result.json、workspace 和模型试跑的 trace。",
        "",
        "在解压后的项目根目录执行以下命令，无需密钥。复核只运行受信的验收器，不执行模型生成的脚本。模型工作区内的代码和缓存仅用于留证，请勿直接运行脚本或加载 pickle。部分会话文件路径较长，Windows 解压时建议使用支持长路径的工具。",
        "",
        "~~~powershell",
        "py -3.13 -B -m bench validate",
        "py -3.13 -B tools/verify_evidence.py",
        "py -3.13 -B tools/audit_challenge.py",
        "py -3.13 -B tools/report_challenge.py",
        "~~~",
        "",
        "[贡献记录](../contributions/C.md)列出正反例、专项测试和四个新增阶段的独立核算方法。",
    ]
    (ROOT / "docs/C-challenge.md").write_text("\n".join(lines) + "\n", encoding="utf8", newline="\n")
    print("Current pilots:", Counter(r["state"] for r in fixed))


if __name__ == "__main__":
    main()
