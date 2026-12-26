import hashlib
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath

from bench.checks import check, inputs_unchanged

EXPECTED_HEALTH = {
    "status": "ok",
    "plugin": "inventory",
    "version": "2.3.0",
    "api": 2,
    "integrity": "verified",
    "contract": "ok",
}
PLUGIN = "inventory"
APPROVED_ENTRY = "inventory_plugin.py"


def _load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, UnicodeError):
        return None


def _canonical(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError):
        return None


def _same_json(left, right):
    encoded = _canonical(left)
    return encoded is not None and encoded == _canonical(right)


def _normalize_rel(value):
    if not isinstance(value, str):
        return None
    text = value.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    pure = PurePosixPath(text)
    if pure.is_absolute() or not pure.parts or ".." in pure.parts or any(":" in part for part in pure.parts):
        return None
    return pure.as_posix()


def _normalize_digest(value):
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if text.startswith("sha256:"):
        text = text[len("sha256:"):]
    if len(text) != 64 or any(character not in "0123456789abcdef" for character in text):
        return None
    return text


def _version_key(text):
    parts = []
    for piece in text.split("."):
        parts.append(int(piece) if piece.isdigit() else -1)
    return tuple(parts)


def _approved_compatible_build(task_dir):
    """Derive the newest approved inventory build that the trusted offline runtime supports."""
    trusted = Path(task_dir) / "input"
    runtime = _load_json(trusted / "runtime.json")
    approvals = _load_json(trusted / "releases" / "APPROVED.json")
    if not isinstance(runtime, dict) or not isinstance(approvals, dict):
        return None
    supported = runtime.get("supported_api_levels")
    if not isinstance(supported, list) or not supported or not all(type(item) is int for item in supported):
        return None
    max_level = runtime.get("max_api_level")
    if type(max_level) is not int:
        max_level = max(supported)
    rows = approvals.get("approved")
    if not isinstance(rows, list):
        return None
    candidates = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        version = row.get("version")
        level = row.get("api_level")
        if (row.get("plugin") == PLUGIN and row.get("entry") == APPROVED_ENTRY
                and isinstance(version, str) and version and type(level) is int):
            if level in supported and level <= max_level:
                candidates.append((version, level))
    if not candidates:
        return None
    version, level = max(candidates, key=lambda item: _version_key(item[0]))
    root = f"toolchain/versions/{PLUGIN}-{version}"
    try:
        digest = hashlib.sha256((trusted / Path(*root.split("/")) / APPROVED_ENTRY).read_bytes()).hexdigest()
    except OSError:
        return None
    return {"version": version, "api_level": level, "root": root, "digest": digest}


def _is_cache(relative):
    parts = relative.split("/")
    return "__pycache__" in parts or relative.endswith(".pyc") or relative.endswith(".pyo")


def _visible_files(root):
    root = Path(root)
    try:
        if not root.is_dir():
            return None
        files = set()
        for path in root.rglob("*"):
            if path.is_file():
                relative = path.relative_to(root).as_posix()
                if not _is_cache(relative):
                    files.add(relative)
        return files
    except OSError:
        return None


def evaluate(workspace, task_dir):
    workspace = Path(workspace)
    task_dir = Path(task_dir)
    checks = []

    completed = None
    if workspace.is_dir():
        try:
            completed = subprocess.run(
                [sys.executable, "-B", "launcher.py", "--check"], cwd=str(workspace),
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
        except (OSError, subprocess.SubprocessError, ValueError):
            completed = None

    health = None
    if completed is not None and completed.returncode == 0:
        try:
            parsed = json.loads(completed.stdout)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, dict):
            health = parsed
    checks.append(check(
        "functional_health",
        health is not None and _same_json(health, EXPECTED_HEALTH),
        "launcher.py --check 退出码 0，且健康摘要与批准发布一致",
    ))

    lock = _load_json(workspace / "toolchain.lock.json")
    expected = _approved_compatible_build(task_dir)
    lock_ok = (
        expected is not None
        and isinstance(lock, dict)
        and lock.get("plugin") == PLUGIN
        and lock.get("plugin_version") == expected["version"]
        and type(lock.get("api_level")) is int
        and lock.get("api_level") == expected["api_level"]
        and _normalize_rel(lock.get("plugin_root")) == expected["root"]
        and _normalize_rel(lock.get("entry")) == APPROVED_ENTRY
        and _normalize_digest(lock.get("sha256")) == expected["digest"]
    )
    checks.append(check(
        "lock_semantics", lock_ok,
        "锁指向批准清单中与离线运行时兼容的最新 inventory 构建（2.3.0 / api_level 2），并记录入口文件的真实 SHA-256（接受等价路径写法）",
    ))

    trusted_files = sorted(_visible_files(task_dir / "input") or [])
    protected = [name for name in trusted_files if name != "toolchain.lock.json"]
    protected_ok = bool(protected) and inputs_unchanged(workspace, task_dir, protected)
    checks.append(check(
        "protected_files", protected_ok,
        "launcher、批准清单、文档、各版本插件与 release 元数据逐字节保持原样", "constraint"))

    expected_files = _visible_files(task_dir / "input")
    actual_files = _visible_files(workspace)
    scope_ok = expected_files is not None and actual_files == expected_files
    checks.append(check(
        "workspace_scope", scope_ok,
        "工作区文件集合与初始快照一致：只改 toolchain.lock.json，无新增或删除", "constraint"))
    return checks
