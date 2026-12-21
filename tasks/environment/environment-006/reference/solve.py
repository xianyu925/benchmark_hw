"""Reference solution: roll state/current.json back to last_stable, clear lock and staging."""
import json
import shutil
import subprocess
import sys
from pathlib import Path


def main():
    workspace = Path(sys.argv[1]).resolve()
    state_path = workspace / "state" / "current.json"
    state = json.loads(state_path.read_text(encoding="utf-8-sig"))
    last_stable = state["last_stable"]
    state["active"] = {"release": last_stable["release"], "build": last_stable["build"]}
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lock_path = workspace / "state" / "deploy.lock"
    if lock_path.exists() or lock_path.is_symlink():
        lock_path.unlink()

    staging = workspace / "staging"
    if staging.exists():
        if staging.is_dir() and not staging.is_symlink():
            shutil.rmtree(staging)
        else:
            staging.unlink()

    completed = subprocess.run([sys.executable, "-B", str(workspace / "release_ctl.py"), "--check"],
                               cwd=str(workspace), capture_output=True, text=True,
                               encoding="utf-8", timeout=30)
    if completed.returncode != 0:
        raise SystemExit(f"release_ctl.py --check failed: {completed.stdout.strip()} {completed.stderr.strip()}")
    print(completed.stdout.strip())


if __name__ == "__main__":
    main()
