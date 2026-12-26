"""Reference solution: lock the newest approved inventory build compatible with the runtime."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

PLUGIN = "inventory"
ENTRY = "inventory_plugin.py"


def version_key(text):
    return tuple(int(piece) if piece.isdigit() else -1 for piece in text.split("."))


def select_compatible(workspace):
    runtime = json.loads((workspace / "runtime.json").read_text(encoding="utf-8-sig"))
    approvals = json.loads((workspace / "releases" / "APPROVED.json").read_text(encoding="utf-8-sig"))
    supported = runtime["supported_api_levels"]
    max_level = runtime.get("max_api_level", max(supported))
    candidates = []
    for row in approvals.get("approved", []):
        if (isinstance(row, dict) and row.get("plugin") == PLUGIN
                and row.get("entry") == ENTRY
                and row.get("api_level") in supported
                and row.get("api_level") <= max_level):
            candidates.append(row)
    if not candidates:
        raise SystemExit("no approved inventory build is compatible with the offline runtime")
    chosen = max(candidates, key=lambda row: version_key(row["version"]))
    root = f"toolchain/versions/{PLUGIN}-{chosen['version']}"
    metadata = json.loads((workspace / Path(*root.split("/")) / "release.json").read_text(encoding="utf-8-sig"))
    if (metadata.get("plugin"), metadata.get("version"), metadata.get("api_level"), metadata.get("entry")) != (
            PLUGIN, chosen["version"], chosen["api_level"], ENTRY):
        raise SystemExit("release metadata does not match the approved row")
    return chosen, root


def main():
    if len(sys.argv) != 2:
        print("usage: solve.py WORKSPACE", file=sys.stderr)
        return 2
    workspace = Path(sys.argv[1]).resolve()
    chosen, root = select_compatible(workspace)
    entry = workspace / Path(*root.split("/")) / ENTRY
    digest = hashlib.sha256(entry.read_bytes()).hexdigest()
    lock = {
        "plugin": PLUGIN,
        "plugin_root": root,
        "plugin_version": chosen["version"],
        "entry": ENTRY,
        "sha256": digest,
        "api_level": chosen["api_level"],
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
