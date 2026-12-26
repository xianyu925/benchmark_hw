"""Reference solution: repair the stale release profile layer and select it in active.json."""
import json
import subprocess
import sys
from pathlib import Path

RELEASE_PROFILE = {
    "data_file": "data/catalog_v2.json",
    "route_prefix": "/v1",
    "audit_enabled": True,
    "page_size": 50,
}


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8", newline="\n")


def main():
    if len(sys.argv) != 2:
        print("usage: solve.py WORKSPACE", file=sys.stderr)
        return 2
    workspace = Path(sys.argv[1]).resolve()
    write_json(workspace / "config" / "profiles" / "release.json", RELEASE_PROFILE)
    active = {"profile": "release", "overrides": {}}
    write_json(workspace / "config" / "active.json", active)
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
