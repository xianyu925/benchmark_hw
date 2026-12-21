"""Reference solution: apply the approved v2 values to service.json and self-check."""
import json
import subprocess
import sys
from pathlib import Path


def main():
    workspace = Path(sys.argv[1]).resolve()
    approval = json.loads((workspace / "APPROVED.json").read_text(encoding="utf-8-sig"))
    config_path = workspace / "service.json"
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    for key in approval["editable"]:
        config[key] = approval[key]
    config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    completed = subprocess.run([sys.executable, "-B", str(workspace / "control.py"), "--check"],
                               cwd=str(workspace), capture_output=True, text=True,
                               encoding="utf-8", timeout=60)
    if completed.returncode != 0:
        raise SystemExit(f"control.py --check failed: {completed.stdout.strip()} {completed.stderr.strip()}")
    print(completed.stdout.strip())


if __name__ == "__main__":
    main()
