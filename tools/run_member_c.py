"""One run per task and phase. Resume skips prior attempts, including failures."""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bench import cli
from tools import isolated_dsh
from tools.verify_evidence import verify

CONFIG = ROOT / "experiments/dsh-flash-isolated.json"


def audit(run):
    events = [
        json.loads(line)
        for line in (run / "trace/agent.jsonl").read_text(encoding="utf8").splitlines()
        if line.strip()
    ]
    raw = [
        json.loads(line)
        for line in (run / "trace/dsh.raw.jsonl").read_text(encoding="utf8").splitlines()
        if line.strip()
    ]
    calls = [e["tool"] for e in raw if e["type"] == "tool_call"]
    result = cli.read_json(run / "result.json")
    execution = cli.read_json(run / "run.json")["execution"]
    return bool(
        raw
        and raw[-1]["type"] == "final"
        and [e["data"] for e in events] == raw
        and set(calls) == {"workspace_shell"}
        and not execution["timed_out"]
        and execution["exit_code"] == 0
        and result["checker_status"] == "ok"
        and "SANDBOX_PREPARATION_FAILED" not in str(raw)
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["pilot", "baseline"])
    parser.add_argument("--workers", type=int, choices=range(1, 7), default=3)
    args = parser.parse_args()
    cfg = cli.load_config(CONFIG)
    if cfg != isolated_dsh.isolated_config():
        raise RuntimeError("Profile has changed")
    key = isolated_dsh.adapter.api_key()
    if key == "replace_with_your_own_key":
        raise RuntimeError("Replace example key locally")
    ids = [k for k, r in cli.task_plan().items() if r["owner"] == "C"]
    if len(ids) != 12:
        raise RuntimeError("Review changed task allocation")
    prior = {}
    for root in (ROOT / "evidence", ROOT / "runs"):
        for path in root.glob("*/run.json"):
            record = cli.read_json(path)
            if record["task_id"] in ids and record["mode"] in ("pilot", "baseline"):
                prior[record["task_id"], record["mode"]] = path.parent

    def run_one(tid):
        if (tid, args.phase) in prior:
            run = prior[tid, args.phase]
        else:
            if args.phase == "baseline":
                pilot = prior[tid, "pilot"]
                data = cli.read_json(pilot / "run.json")
                if (
                    not audit(pilot)
                    or data["config"] != cfg
                    or data["task_sha256"] != cli.fingerprint(cli.find_task(tid))
                    or data["harness_sha256"] != cli.harness_fingerprint()
                ):
                    raise RuntimeError("Review pilot before baseline: " + tid)
            _, run = cli.execute_run(tid, args.phase, cfg)
        if any(key.encode() in p.read_bytes() for p in run.rglob("*") if p.is_file()):
            raise RuntimeError("Sensitive content detected; do not archive " + run.name)
        archive = ROOT / "evidence" / run.name
        if not archive.exists() and cli.main(["archive", run.name]):
            raise RuntimeError(run.name)
        verify(archive)
        if not audit(archive):
            raise RuntimeError("Review environment/trace: " + run.name)
        print("audited", run.name, flush=True)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(run_one, ids))


if __name__ == "__main__":
    main()
