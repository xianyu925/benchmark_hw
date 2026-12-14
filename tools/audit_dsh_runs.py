"""Separate functional acceptance from observed DSH infrastructure failures."""
import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bench import cli


def audit(config_path, output):
    config_hash = cli.digest(cli.load_config(config_path))
    latest = {}
    for path in sorted(list((ROOT / "runs").glob("*/run.json")) + list((ROOT / "evidence").glob("*/run.json"))):
        record = cli.read_json(path)
        if record.get("mode") != "pilot" or record.get("config_sha256") != config_hash:
            continue
        if record["task_id"] not in latest or record["created_at"] > latest[record["task_id"]][0]["created_at"]:
            latest[record["task_id"]] = record, path.parent
    rows = []
    for task_path in cli.task_dirs():
        meta = cli.read_json(task_path)
        row = {"task_id": meta["id"], "run_id": "", "goal_acceptance": None,
               "sandbox_preparation_errors": 0, "current_version": False, "status": "not_run"}
        if meta["id"] in latest:
            record, run = latest[meta["id"]]
            row["run_id"] = run.name
            row["current_version"] = record["task_sha256"] == cli.fingerprint(task_path.parent) and record.get("harness_sha256") == cli.harness_fingerprint()
            trace_path = run / "trace/agent.jsonl"
            if trace_path.exists():
                for line in trace_path.read_text(encoding="utf-8-sig").splitlines():
                    if not line.strip():
                        continue
                    event = json.loads(line)
                    native = event.get("data", {})
                    if event.get("source") == "dsh" and event.get("event") == "tool_result" and native.get("error", {}).get("code") == "SANDBOX_PREPARATION_FAILED":
                        row["sandbox_preparation_errors"] += 1
            result = cli.read_json(run / "result.json") if (run / "result.json").exists() else None
            if result and result.get("checker_status") == "ok":
                row["goal_acceptance"] = result["checker_success"]
            if not row["current_version"]:
                row["status"] = "stale_version"
            elif row["sandbox_preparation_errors"]:
                row["status"] = "environment_affected"
            elif not result or cli.check_trace(run) != "present":
                row["status"] = "incomplete_evidence"
            elif result.get("checker_status") != "ok":
                row["status"] = "checker_error"
            else:
                row["status"] = "pilot_accepted" if row["goal_acceptance"] else "pilot_rejected"
        rows.append(row)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "environment_audit.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    summary = {"mode": "pilot", "config_sha256": config_hash, "task_count": len(rows),
               "goal_acceptance_count": sum(r["goal_acceptance"] is True for r in rows),
               "environment_affected_count": sum(r["status"] == "environment_affected" for r in rows),
               "formal_model_success_rate": None,
               "note": "Acceptance alone does not establish a valid experiment. SANDBOX_PREPARATION_FAILED is an observed environment fault; do not attribute it to model capability.",
               "tasks": rows}
    cli.write_json(output / "environment_audit.json", summary)
    print(json.dumps({k: v for k, v in summary.items() if k != "tasks"}, ensure_ascii=False, indent=2))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=str(ROOT / "experiments/dsh-flash.json"))
    parser.add_argument("--out", default=str(ROOT / "results/dsh-pilot"))
    args = parser.parse_args()
    audit(args.config, args.out)
