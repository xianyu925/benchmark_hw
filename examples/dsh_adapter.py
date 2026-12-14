"""Run pinned DSH headless and preserve native events. Never executes a reference solution."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def api_key():
    value = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if value:
        return value
    path = ROOT / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            match = re.fullmatch(r"\s*(?:export\s+)?(?:DEEPSEEK_API_KEY|APIKEY)\s*=\s*(.*?)\s*", line)
            if match:
                value = match[1]
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                if value:
                    return value
    raise ValueError("Set DEEPSEEK_API_KEY in the environment or project .env (never in baseline JSON)")


def runtime(config):
    local = ROOT / ".runtime/node/node_modules/node/bin" / ("node.exe" if os.name == "nt" else "node")
    node = str(local) if local.is_file() else shutil.which("node")
    if not node:
        raise ValueError("Node.js is missing; see the Agent setup instructions in README.md")
    version = subprocess.check_output([node, "--version"], text=True, timeout=10).strip()
    parsed = tuple(map(int, version.lstrip("v").split(".")[:3]))
    if not ((parsed[0] == 24 and parsed >= (24, 22, 3)) or parsed >= (26, 13, 1)):
        raise ValueError(f"DSH requires Node ^24.22.3 or >=26.13.1; found {version}")
    entry = ROOT / "tools/dsh/node_modules/@deepseek-ai/dsh/lib/bin.js"
    package = entry.parent.parent / "package.json"
    if not entry.is_file():
        raise ValueError("DSH is missing; install tools/dsh dependencies")
    installed = read_json(package)["version"]
    if installed != config["agent_framework_version"]:
        raise ValueError(f"DSH version mismatch: installed {installed}, config {config['agent_framework_version']}")
    return node, entry, version


def normalize_event(row):
    if not isinstance(row, dict) or not isinstance(row.get("type"), str):
        raise ValueError("DSH stdout must contain JSON objects with a type string")
    return {"source": "dsh", "event": row["type"], "data": row}


def patch_rows(config, profile, workspace=None, base_url="", trace_dir=None):
    rows = [{"id": "agent-default-model", "config": {"provider": "deepseek-official",
             "model": config["model"], "reasoningEffort": config["reasoning_effort"]}}]
    # Fix the single-agent, offline-task tool budget; do not inherit user skills or delegation.
    for plugin in ("tool-subagent", "tool-subagent-fork", "tool-subagent-control", "tool-agent-team",
                   "tool-workflow", "tool-web", "skill-filesystem", "tool-skill", "agent-instructions"):
        rows.append({"id": plugin, "disabled": True})
    if profile not in {"filesystem_terminal", "browser_only", "api_only"}:
        raise ValueError(f"Unknown tool profile: {profile}")
    if profile != "filesystem_terminal":
        service = __import__("urllib.parse", fromlist=["urlsplit"]).urlsplit(base_url)
        if service.scheme != "http" or service.hostname != "127.0.0.1":
            raise ValueError("Browser/API tasks require the run's loopback service URL")
        base = ROOT / "tools/dsh/node_modules/@deepseek-ai/dsh-base/cordis.patch.yml"
        native_tools = set(re.findall(r"- id: (tool-[a-z-]+)", base.read_text(encoding="utf-8")))
        rows.extend({"id": plugin, "disabled": True} for plugin in sorted(native_tools)
                    if plugin not in {"tool-registry-native", "tool-registry-ptc"})
        rows.append({"insert": [{"id": "verifyflow-tools", "name": (ROOT / "tools/dsh/benchmark-tools.mjs").as_uri(),
                     "config": {"profile": profile, "workspace": str(workspace), "baseURL": base_url,
                                "traceDir": str(trace_dir), "browserChannel": config.get("browser_channel", "msedge")}}]})
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--workspace")
    parser.add_argument("--prompt")
    parser.add_argument("--trace")
    parser.add_argument("--base-url", default="")
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args(argv)
    try:
        config = read_json(args.config)
        node, entry, version = runtime(config)
        key = api_key()
        if args.preflight:
            print(json.dumps({"dsh_version": config["agent_framework_version"], "node_version": version,
                              "model": config["model"], "model_version": config["model_version"],
                              "api_key_present": bool(key), "supported_profiles": ["filesystem_terminal", "api_only", "browser_only"],
                              "model_called": False}, ensure_ascii=False, indent=2))
            return 0
        if not all((args.workspace, args.prompt, args.trace)):
            raise ValueError("workspace, prompt and trace are required for execution")
        workspace = Path(args.workspace).resolve()
        trace = Path(args.trace).resolve()
        trace.parent.mkdir(parents=True, exist_ok=True)
        profile = os.environ.get("BENCH_TOOL_PROFILE", "filesystem_terminal")
        patch_path = trace.parent / "dsh.patch.json"
        patch_path.write_text(json.dumps(patch_rows(config, profile, workspace, args.base_url, trace.parent), indent=2), encoding="utf-8")
        prompt = ("Complete the task in the current workspace using the supplied tools. "
                  "All task inputs are in this workspace. Do not read parent directories, benchmark "
                  "reference solutions, validators, other runs, secrets or user files. "
                  "Write deliverables to this workspace; do not merely describe a solution.\n\n" +
                  Path(args.prompt).read_text(encoding="utf-8-sig"))
        env = {k: v for k, v in os.environ.items() if not k.startswith("BENCH_") and not k.startswith("DSH_")}
        env.update(DEEPSEEK_API_KEY=key, DSH_HOME=str(trace.parent / "dsh-home"),
                   PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        env["PATH"] = str(Path(node).parent) + os.pathsep + env.get("PATH", "")
        command = [node, str(entry), "headless", "--patch", str(patch_path), "--json",
                   "--permission-mode", "workspace-write", "--approval-policy", "never", "-"]
        malformed = False
        final = False
        with (trace.parent / "dsh.stderr.log").open("w", encoding="utf-8") as err, \
                (trace.parent / "dsh.raw.jsonl").open("w", encoding="utf-8") as raw, \
                trace.open("w", encoding="utf-8") as events:
            process = subprocess.Popen(command, cwd=workspace, env=env, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=err, text=True, encoding="utf-8",
                                       errors="replace")
            try:
                process.stdin.write(prompt)
                process.stdin.close()
                for line in process.stdout:
                    raw.write(line)
                    raw.flush()
                    if not line.strip():
                        continue
                    try:
                        row = json.loads(line)
                        normalized = normalize_event(row)
                    except ValueError:
                        malformed = True
                        continue
                    events.write(json.dumps(normalized, ensure_ascii=False) + "\n")
                    events.flush()
                    final |= row["type"] == "final"
                code = process.wait()
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        if code or malformed or not final:
            print("DSH did not complete a valid event stream; inspect trace/dsh.stderr.log and dsh.raw.jsonl", file=sys.stderr)
            return code or 2
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(f"DSH adapter error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
