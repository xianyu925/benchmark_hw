"""Reference solution: repair build.json, purge stale release files, rebuild."""
import json
import subprocess
import sys
from pathlib import Path


def main():
    workspace = Path(sys.argv[1]).resolve()
    approval = json.loads((workspace / "approvals" / "APPROVED.json").read_text(encoding="utf-8-sig"))
    config_path = workspace / "build.json"
    previous = json.loads(config_path.read_text(encoding="utf-8-sig"))
    channel = previous.get("channel") if isinstance(previous, dict) else None
    if not isinstance(channel, str) or not channel:
        channel = approval["channel"]
    # Rebuild from the approved release order and drop stale keys such as legacy_compat.
    config = {
        "source_dir": approval["source_dir"],
        "version": approval["version"],
        "include": list(approval["include"]),
        "output_dir": approval["output_dir"],
        "manifest_name": approval["manifest_name"],
        "channel": channel,
    }
    config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    output_dir = (workspace / approval["output_dir"]).resolve()
    workspace_resolved = workspace.resolve()
    output_dir.relative_to(workspace_resolved)  # refuse anything outside the workspace
    if output_dir.is_dir():
        for entry in sorted(output_dir.iterdir()):
            if entry.is_dir() and not entry.is_symlink():
                import shutil
                shutil.rmtree(entry)
            else:
                entry.unlink()

    for args in (["--build"], ["--verify"]):
        result = subprocess.run([sys.executable, "-B", str(workspace / "build.py"), *args],
                                cwd=str(workspace), capture_output=True, text=True,
                                encoding="utf-8", timeout=60)
        if result.returncode != 0:
            raise SystemExit(f"build.py {' '.join(args)} failed: {result.stdout.strip()} {result.stderr.strip()}")
    print("repaired build configuration and rebuilt dist/release")


if __name__ == "__main__":
    main()
