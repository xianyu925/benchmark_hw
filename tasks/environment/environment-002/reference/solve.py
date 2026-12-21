"""Reference solution: lock the approved inventory 2.3.0 artifact with its real digest."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

APPROVED_ROOT = "toolchain/versions/inventory-2.3.0"
ENTRY = "inventory_plugin.py"


def main():
    if len(sys.argv) != 2:
        print("usage: solve.py WORKSPACE", file=sys.stderr)
        return 2
    workspace = Path(sys.argv[1]).resolve()
    entry = workspace / Path(*APPROVED_ROOT.split("/")) / ENTRY
    digest = hashlib.sha256(entry.read_bytes()).hexdigest()
    lock = {
        "plugin": "inventory",
        "plugin_root": APPROVED_ROOT,
        "plugin_version": "2.3.0",
        "entry": ENTRY,
        "sha256": digest,
        "api_level": 2,
    }
    (workspace / "toolchain.lock.json").write_text(
        json.dumps(lock, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    completed = subprocess.run(
        [sys.executable, "-B", "launcher.py", "--check"], cwd=str(workspace),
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
