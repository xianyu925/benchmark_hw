"""Run trusted C solutions from input and source alone in the isolated tool image."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bench import cli
from tools.isolated_dsh import IMAGE


def verify(tid):
    task = cli.find_task(tid)
    with tempfile.TemporaryDirectory(prefix="check-c-", dir=ROOT / "results") as folder:
        target = Path(folder)
        case = target / "case"
        shutil.copytree(task / "input", case)
        for p in (task / "reference").glob("*.py"):
            shutil.copyfile(p, target / p.name)
        # Match tools/dsh/isolation/workspace.mjs. Never mount the checker,
        # the JSON answer keys, archived model files or host credentials.
        args = [
            "docker",
            "run",
            "--pull=never",
            "--rm",
            "--network=none",
            "--read-only",
            "--pids-limit=96",
            "--cpus=1",
            "--memory=512m",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--tmpfs=/tmp:rw,nosuid,size=64m",
            "--mount",
            f"type=bind,source={target},target=/work",
            "-w",
            "/work",
            IMAGE,
            "timeout",
            "50",
            "sh",
            "-c",
            "python3 -B solve.py case",
        ]
        start = time.monotonic()
        process = subprocess.run(args, check=True, timeout=60)
        elapsed = round(time.monotonic() - start, 3)
        checks = runpy.run_path(str(task / "verify.py"))["evaluate"](case, task)
        failed = [c["id"] for c in checks if not c["passed"]]
        if not checks or failed:
            raise ValueError((tid, failed))
        return dict(
            task=tid,
            task_sha256=cli.fingerprint(task),
            image=IMAGE,
            elapsed_seconds=elapsed,
            exit_code=process.returncode,
            checks=len(checks),
            failed=failed,
        )


if __name__ == "__main__":
    out = ROOT / "results/challenge"
    out.mkdir(exist_ok=True, parents=True)
    summary = []
    for i in [2, 4, 5]:
        row = verify(f"planning-{i:03}")
        summary.append(row)
        print(json.dumps(row), flush=True)
    cli.write_json(out / "sandbox.json", summary)
