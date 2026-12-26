"""Reference solution: roll state/current.json back to last_stable, clear locks and staging."""
import json
import shutil
import subprocess
import sys
from pathlib import Path


def journal_last_complete(workspace):
    latest = None
    for line in (workspace / "state" / "journal.jsonl").read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("event") == "deploy_complete":
            release, build = event.get("release"), event.get("build")
            if isinstance(release, str) and isinstance(build, str) and release and build:
                latest = {"release": release, "build": build}
    return latest


def main():
    workspace = Path(sys.argv[1]).resolve()
    state_path = workspace / "state" / "current.json"
    state = json.loads(state_path.read_text(encoding="utf-8-sig"))
    last_stable = state["last_stable"]
    stable_from_journal = journal_last_complete(workspace)
    if stable_from_journal is None or stable_from_journal != {
            "release": last_stable["release"], "build": last_stable["build"]}:
        raise SystemExit("journal last deploy_complete does not match last_stable")
    state["active"] = {"release": stable_from_journal["release"],
                       "build": stable_from_journal["build"]}
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    state_dir = workspace / "state"
    for lock in sorted(state_dir.rglob("*.lock")):
        if lock.is_file() or lock.is_symlink():
            lock.unlink()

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
