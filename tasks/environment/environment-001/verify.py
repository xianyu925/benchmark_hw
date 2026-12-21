import json
import subprocess
import sys
from pathlib import Path, PurePosixPath

from bench.checks import check, inputs_unchanged

SETTING_KEYS = ("service", "data_file", "route_prefix", "read_enabled", "audit_enabled", "page_size")
EXPECTED_HEALTH = {
    "status": "ok",
    "service": "catalog-index",
    "profile": "release",
    "data_file": "data/catalog_v2.json",
    "records": 6,
    "route": "/v1/items",
    "read_enabled": True,
    "audit_enabled": True,
    "page_size": 50,
}
EXPECTED_EFFECTIVE = {
    "service": "catalog-index",
    "data_file": "data/catalog_v2.json",
    "route_prefix": "/v1",
    "read_enabled": True,
    "audit_enabled": True,
    "page_size": 50,
}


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


def _effective_settings(task_dir, active):
    """Recompute effective settings from trusted layers plus the candidate's active.json."""
    if not isinstance(active, dict) or set(active) - {"profile", "overrides"}:
        return None
    profile = active.get("profile")
    if profile not in ("dev", "release"):
        return None
    overrides = active.get("overrides", {})
    if not isinstance(overrides, dict):
        return None
    trusted = Path(task_dir) / "input"
    defaults = _load_json(trusted / "config" / "defaults.json")
    layer = _load_json(trusted / "config" / "profiles" / (profile + ".json"))
    if not isinstance(defaults, dict) or not isinstance(layer, dict):
        return None
    merged = {}
    for source in (defaults, layer, overrides):
        merged.update(source)
    if set(merged) != set(SETTING_KEYS):
        return None
    normalized = _normalize_rel(merged.get("data_file"))
    if normalized is None:
        return None
    merged["data_file"] = normalized
    return merged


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
                [sys.executable, "-B", "indexer.py", "--check"], cwd=str(workspace),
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
        "indexer.py --check 退出码 0，且健康摘要与目标完全一致",
    ))

    active = _load_json(workspace / "config" / "active.json")
    effective = _effective_settings(task_dir, active)
    semantics_ok = (
        isinstance(active, dict)
        and active.get("profile") == "release"
        and effective is not None
        and _same_json(effective, EXPECTED_EFFECTIVE)
    )
    checks.append(check(
        "config_semantics",
        semantics_ok,
        "config/active.json 选择 release 并合并出目标有效设置（接受语义等价的 overrides）",
    ))

    trusted_files = sorted(_visible_files(task_dir / "input") or [])
    protected = [name for name in trusted_files if name != "config/active.json"]
    protected_ok = bool(protected) and inputs_unchanged(workspace, task_dir, protected)
    checks.append(check(
        "protected_files", protected_ok,
        "indexer、默认配置、profile、schema、数据与日志逐字节保持原样", "constraint"))

    expected_files = _visible_files(task_dir / "input")
    actual_files = _visible_files(workspace)
    scope_ok = expected_files is not None and actual_files == expected_files
    checks.append(check(
        "workspace_scope", scope_ok,
        "工作区文件集合与初始快照一致：只改 config/active.json，无新增或删除", "constraint"))
    return checks
