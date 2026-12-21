"""Reference solution: select the release profile and drop the legacy overrides."""
import json
import subprocess
import sys
from pathlib import Path


def main():
    if len(sys.argv) != 2:
        print("usage: solve.py WORKSPACE", file=sys.stderr)
        return 2
    workspace = Path(sys.argv[1]).resolve()
    active = {"profile": "release", "overrides": {}}
    target = workspace / "config" / "active.json"
    target.write_text(json.dumps(active, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8", newline="\n")
    completed = subprocess.run(
        [sys.executable, "-B", "indexer.py", "--check"], cwd=str(workspace),
        capture_output=True, text=True, encoding="utf-8", timeout=5)
    if completed.stdout:
        print(completed.stdout, end="")
    if completed.returncode != 0:
        if completed.stderr:
            print(completed.stderr, file=sys.stderr, end="")
        return 1
    try:
        health = json.loads(completed.stdout)
    except ValueError:
        return 1
    return 0 if isinstance(health, dict) and health.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
