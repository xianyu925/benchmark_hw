"""DSH filesystem profile for offline, single-workspace Docker tools."""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from examples import dsh_adapter as adapter

PLUGIN = ROOT / "tools/dsh/isolation/workspace.mjs"
IMAGE = "sha256:1acc583eae14dc672aeab2274861c1283ed5a631556b4417169588d4328a7f7a"
native = adapter.patch_rows


def isolated_config():
    cfg = adapter.read_json(ROOT / "experiments/dsh-flash.json")
    cfg["command"][1] = "{repo}/tools/isolated_dsh.py"
    cfg["tool_permissions"].update(
        filesystem="One workspace mounted at /work, read-only root, temporary /tmp",
        terminal="workspace_shell: Alpine sh, Python 3.13, one fresh Docker container per command",
        network="DSH provider only, no network in tool container",
    )
    cfg["docker_image"] = IMAGE
    cfg["isolation_sha256"] = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in [Path(__file__), PLUGIN]
    }
    return cfg


def restricted(config, profile, workspace=None, base_url="", trace_dir=None):
    if config != isolated_config() or profile != "filesystem_terminal":
        raise ValueError("Unexpected configuration or tool profile")
    rows = native(config, profile, workspace, base_url, trace_dir)
    manifest = ROOT / "tools/dsh/node_modules/@deepseek-ai/dsh-base/cordis.patch.yml"
    tools = set(re.findall(r"- id: (tool-[a-z-]+)", manifest.read_text(encoding="utf-8")))
    disabled = {r["id"] for r in rows if r.get("disabled")}
    for tool in sorted(tools - disabled - {"tool-registry-native", "tool-registry-ptc"}):
        rows.append({"id": tool, "disabled": True})
    rows.append({"insert": [{"id": "verifyflow-workspace", "name": PLUGIN.as_uri(),
                             "config": {"workspace": str(workspace), "image": IMAGE}}]})
    return rows


if __name__ == "__main__":
    if sys.argv[1:] == ["--generate"]:
        target = ROOT / "experiments/dsh-flash-isolated.json"
        target.write_text(json.dumps(isolated_config(), indent=2) + "\n", encoding="utf8", newline="\n")
    else:
        adapter.patch_rows = restricted
        raise SystemExit(adapter.main())
