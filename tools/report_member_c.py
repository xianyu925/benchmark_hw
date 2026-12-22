"""Produce task-level results and verify frozen evidence. Never calls a model."""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bench import cli
from tools import audit_dsh_runs
from tools.run_member_c import CONFIG, audit
from tools.verify_evidence import verify


def main():
    output = ROOT / "results"
    config = cli.load_config(CONFIG)
    offline = cli.read_json(output / "c-offline/index.json")
    records = {}
    for phase in ("pilot", "baseline"):
        sub = output / ("c-" + phase)
        cli.report(CONFIG, sub, phase)
        with (sub / "baseline.csv").open(encoding="utf-8-sig") as f:
            records[phase] = {r["task_id"]: r for r in csv.DictReader(f)}
    audit_dsh_runs.audit(CONFIG, output / "c-audit")
    rows = []
    for task, entry in cli.task_plan().items():
        if entry["owner"] != "C":
            continue
        folder = cli.find_task(task)
        meta = cli.read_json(folder / "task.json")
        for label in ("reference", "independent", "counterexample", "pilot", "baseline"):
            model = label in records
            run_id = records[label][task]["run_id"] if model else offline[task][label]
            if not run_id:
                raise ValueError("Missing evidence: " + task + " " + label)
            run = ROOT / "evidence" / run_id
            verify(run)
            info = cli.read_json(run / "run.json")
            result = cli.read_json(run / "result.json")
            if (
                info["mode"] != ("manual" if label in {"independent", "counterexample"} else label)
                or info["task_id"] != task
                or info["task_sha256"] != cli.fingerprint(folder)
                or info["harness_sha256"] != cli.harness_fingerprint()
                or result["checker_status"] != "ok"
                or not model
                and result["checker_success"] != (label != "counterexample")
            ):
                raise ValueError("Inconsistent or stale evidence: " + run_id)
            events = []
            if model:
                if info["config"] != config or not audit(run):
                    raise ValueError("Audit failed: " + run_id)
                events = [
                    json.loads(line)
                    for line in (run / "trace/dsh.raw.jsonl").read_text(encoding="utf8").splitlines()
                    if line.strip()
                ]
                if events[-1]["reason"]["kind"] != "completed":
                    raise ValueError("Unexpected final event: " + run_id)
            calls = [e for e in events if e["type"] == "tool_call"]
            replies = [e for e in events if e["type"] == "tool_result"]
            if sorted(e["callId"] for e in calls) != sorted(e["callId"] for e in replies):
                raise ValueError("Mismatched tool results: " + run_id)
            codes = [json.loads(e["result"])["code"] for e in replies]
            if any(c in (125, 126, 127) for c in codes):
                raise ValueError("Check tool execution: " + run_id)
            proc = info.get("execution", {})
            rows.append(
                dict(
                    task_id=task,
                    title=meta["title"],
                    capabilities=" ".join(meta["capabilities"]),
                    phase=label,
                    run_id=run_id,
                    git_commit=info["git_commit"],
                    checks=len(result["checks"]),
                    passed=sum(c["passed"] for c in result["checks"]),
                    accepted=result["checker_success"],
                    checker_status=result["checker_status"],
                    trace_status=result["trace_status"],
                    exit_code=proc.get("exit_code"),
                    timed_out=proc.get("timed_out"),
                    seconds=proc.get("elapsed_seconds"),
                    events=len(events),
                    calls=len(calls),
                    nonzero_commands=sum(c != 0 for c in codes),
                    environment_audit="checked" if model else "",
                    config_sha256=info["config_sha256"],
                )
            )
    with (output / "member-c.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print("Verified", len(rows), "records")


if __name__ == "__main__":
    main()
