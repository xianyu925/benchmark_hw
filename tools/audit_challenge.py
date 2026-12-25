"""Verify archived C attempts against their own immutable task versions.

Use a trusted checkout or the supplied evidence bundle. Only trusted task checkers
are loaded, never scripts produced in an Agent workspace.
"""
import csv
import json
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bench import cli
from tools.verify_evidence import verify

OUTPUT = ROOT / "results/challenge"
CONFIG = cli.load_config(ROOT / "experiments/dsh-flash-isolated.json")


def inspect(run):
    verify(run)
    r = cli.read_json(run / "run.json")
    tid = r["task_id"]
    t = cli.find_task(tid)
    current = cli.fingerprint(t) == r["task_sha256"]
    if not current:
        t = OUTPUT / "versions" / r["task_sha256"] / tid
    if cli.fingerprint(t) != r["task_sha256"] or r["harness_sha256"] != cli.harness_fingerprint():
        raise ValueError("Missing or stale task snapshot " + run.name)
    recorded = cli.read_json(run / "result.json")
    checks = runpy.run_path(str(t / "verify.py"))["evaluate"](run / "workspace", t)
    verdict = {c["id"]: c["passed"] for c in checks}
    failed = [k for k, v in verdict.items() if not v]
    if (
        recorded["checker_status"] != "ok"
        or recorded["checker_success"] != (not failed)
        or verdict != {c["id"]: c["passed"] for c in recorded["checks"]}
    ):
        raise ValueError("Recorded checks differ: " + run.name)
    ex = r.get("execution", {})
    stats = dict(
        unsupported=0,
        shell_unknown=0,
        unanswered=0,
        calls=0,
        results=0,
        nonzero=0,
        truncated=0,
        final=False,
        events=0,
    )
    state = "accepted" if not failed else "rejected"
    if r["mode"] == "pilot":
        if r["config"] != CONFIG or r["config_sha256"] != cli.digest(CONFIG):
            raise ValueError(run.name)
        native = [
            json.loads(x)
            for x in (run / "trace/dsh.raw.jsonl").read_text(encoding="utf8").splitlines()
            if x.strip()
        ]
        normalized = [
            json.loads(x)["data"]
            for x in (run / "trace/agent.jsonl").read_text(encoding="utf8").splitlines()
            if x.strip()
        ]
        if not native or native != normalized:
            raise ValueError("Missing or conflicting trace " + run.name)
        stats["events"] = len(native)
        seen = {}
        stats["unsupported"] = 0
        for event in native:
            if "SANDBOX_PREPARATION_FAILED" in str(event):
                raise ValueError("Sandbox fault " + run.name)
            if event["type"] == "tool_call":
                seen[event["callId"]] = event["tool"]
                stats["calls"] += 1
            elif event["type"] == "tool_result":
                tool = seen.pop(event["callId"])
                if tool != "workspace_shell":
                    if event.get("status") != "error":
                        raise ValueError("Unexpected tool executed " + run.name)
                    stats["unsupported"] += 1
                    continue
                stats["results"] += 1
                if event.get("truncated"):
                    stats["truncated"] += 1
                    continue
                if event.get("status") != "completed":
                    raise ValueError("Agent tool error: " + run.name)
                v = json.loads(event["result"])
                if v["code"] != 0:
                    stats["nonzero"] += 1
                if v["code"] == -1:
                    stats["shell_unknown"] += 1
                if v["code"] == 125:
                    raise ValueError("Container error: " + run.name)
        stats["unanswered"] = len(seen)
        stats["final"] = native[-1]["type"] == "final" and native[-1]["reason"]["kind"] == "completed"
        if ex["timed_out"] and ex["elapsed_seconds"] >= CONFIG["budget_seconds"]:
            state = "budget_exhausted" if failed else "accepted_at_timeout"
        elif not stats["final"] or seen or ex["exit_code"] != 0:
            state = "review_environment"
        else:
            state = "failed_checks" if failed else "passed"
    missing = []
    if tid in {"planning-002", "planning-004", "planning-005"}:
        first = {"planning-002": "route", "planning-004": "packing", "planning-005": "rollout"}[tid]
        for name in [first, "review", "field_result", "joint_result", "ring_result", "duo_result"]:
            if (
                name == first
                or (t / "input" / (name.removesuffix("_result") + ".json")).is_file()
                or name == "review"
            ):
                if not (run / "workspace" / (name + ".json")).is_file():
                    missing.append(name + ".json")
    return dict(
        task_id=tid,
        mode=r["mode"],
        run_id=run.name,
        current=current,
        revision=r["git_commit"][:7],
        task_sha256=r["task_sha256"],
        state=state,
        seconds=ex.get("elapsed_seconds"),
        exit_code=ex.get("exit_code"),
        timeout=ex.get("timed_out"),
        passed=len(verdict) - len(failed),
        checks=len(verdict),
        failed_checks=" ".join(failed),
        missing_files=" ".join(missing),
        **stats
    )


def main():
    rows = []
    for p in sorted((ROOT / "evidence").glob("*/run.json")):
        if cli.read_json(p)["task_id"].split("-")[0] in {"planning", "documents"}:
            rows.append(inspect(p.parent))
    OUTPUT.mkdir(exist_ok=True, parents=True)
    with (OUTPUT / "audit.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print("Verified", len(rows), "archives and replayed checks")
    for r in rows:
        if r["mode"] == "pilot" and r["task_id"] in ("planning-002", "planning-004", "planning-005"):
            print(r["run_id"], r["current"], r["state"], r["seconds"], r["failed_checks"])


if __name__ == "__main__":
    main()
