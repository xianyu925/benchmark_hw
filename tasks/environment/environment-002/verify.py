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
APPROVED_ROOT = "toolchain/versions/inventory-2.3.0"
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
    try:
        approved_file = task_dir / "input" / Path(*APPROVED_ROOT.split("/")) / APPROVED_ENTRY
        expected_digest = hashlib.sha256(approved_file.read_bytes()).hexdigest()
    except OSError:
        expected_digest = None
    lock_ok = (
        isinstance(lock, dict)
        and lock.get("plugin") == "inventory"
        and lock.get("plugin_version") == "2.3.0"
        and type(lock.get("api_level")) is int
        and lock.get("api_level") == 2
        and _normalize_rel(lock.get("plugin_root")) == APPROVED_ROOT
        and _normalize_rel(lock.get("entry")) == APPROVED_ENTRY
        and expected_digest is not None
        and _normalize_digest(lock.get("sha256")) == expected_digest
    )
    checks.append(check(
        "lock_semantics", lock_ok,
        "锁按批准清单指向 inventory 2.3.0，并记录入口文件的真实 SHA-256（接受等价路径写法）",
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
