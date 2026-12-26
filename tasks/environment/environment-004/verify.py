"""Trusted checker for environment-004.

The expected release bytes and hashes are recomputed here from the pristine
task input (approval record + src/app-v2).  The candidate's own --verify
output is only one signal among several and is never trusted on its own.
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath

from bench.checks import check

PLACEHOLDER = "__VERSION__"
PROTECTED_FILES = ("build.py", "RELEASE_NOTES.md", "approvals/APPROVED.json")


def _load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return None


def _norm_rel(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("\\", "/")
    if text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        return None
    path = PurePosixPath(text)
    if not path.parts or any(part in ("", "..") for part in path.parts):
        return None
    return path.as_posix()


def _render_source(path, version):
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    text = raw.decode("utf-8")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace(PLACEHOLDER, version)
    return text.encode("utf-8")


def _independent_expected(task_dir):
    """Return (data_files, manifest_bytes, payload_entries) or None."""
    approval = _load(task_dir / "input" / "approvals" / "APPROVED.json")
    if not isinstance(approval, dict):
        return None
    try:
        version = approval["version"]
        source_dir = _norm_rel(approval["source_dir"])
        include = approval["include"]
        if not isinstance(version, str) or not isinstance(include, list) or not include or source_dir is None:
            return None
        source_root = task_dir / "input" / source_dir
        data_files = {}
        for entry in include:
            rel = _norm_rel(entry)
            if rel is None or rel in data_files:
                return None
            data_files[rel] = _render_source(source_root / rel, version)
        files_meta = [
            {"path": rel, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
            for rel, data in sorted(data_files.items())
        ]
        manifest = {
            "manifest_version": 1,
            "version": version,
            "source_dir": source_dir,
            "files": files_meta,
        }
        manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        payload = dict(data_files)
        payload[str(approval["manifest_name"])] = manifest_bytes
        entries = [
            {"path": rel, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
            for rel, data in sorted(payload.items())
        ]
        return approval, data_files, manifest_bytes, entries
    except (OSError, KeyError, TypeError, UnicodeError, ValueError):
        return None


def _manifest_semantics(manifest, approval, data_files):
    if not isinstance(manifest, dict):
        return False
    if manifest.get("manifest_version") != 1:
        return False
    if manifest.get("version") != approval.get("version"):
        return False
    if manifest.get("source_dir") != _norm_rel(approval.get("source_dir")):
        return False
    entries = manifest.get("files")
    if not isinstance(entries, list) or len(entries) != len(data_files):
        return False
    wanted = {
        rel: (hashlib.sha256(data).hexdigest(), len(data))
        for rel, data in data_files.items()
    }
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            return False
        rel = entry.get("path")
        if not isinstance(rel, str) or rel not in wanted or rel in seen:
            return False
        seen.add(rel)
        digest = entry.get("sha256")
        size = entry.get("size")
        if not isinstance(digest, str) or digest.lower() != wanted[rel][0]:
            return False
        if type(size) is not int or size != wanted[rel][1]:
            return False
    return seen == set(wanted)


def _protected_ok(workspace, task_dir):
    trusted = task_dir / "input"
    for name in PROTECTED_FILES:
        try:
            if (workspace / name).read_bytes() != (trusted / name).read_bytes():
                return False
        except OSError:
            return False
    try:
        wanted = {
            p.relative_to(trusted).as_posix(): p
            for p in (trusted / "src").rglob("*") if p.is_file()
        }
        actual = {
            p.relative_to(workspace).as_posix(): p
            for p in (workspace / "src").rglob("*") if p.is_file()
        }
        if set(wanted) != set(actual):
            return False
        if not all(wanted[name].read_bytes() == actual[name].read_bytes() for name in wanted):
            return False
    except OSError:
        return False
    return True


CONFIG_KEYS = {"source_dir", "version", "include", "output_dir", "manifest_name", "channel"}


def _config_ok(workspace, approval):
    config = _load(workspace / "build.json")
    if not isinstance(config, dict) or not isinstance(approval, dict):
        return False
    if set(config) != CONFIG_KEYS:
        return False
    try:
        if config.get("version") != approval["version"]:
            return False
        if config.get("channel") != approval["channel"]:
            return False
        if _norm_rel(config.get("source_dir")) != _norm_rel(approval["source_dir"]):
            return False
        if _norm_rel(config.get("output_dir")) != _norm_rel(approval["output_dir"]):
            return False
        if _norm_rel(config.get("manifest_name")) != _norm_rel(approval["manifest_name"]):
            return False
        include = config.get("include")
        wanted = approval["include"]
        if not isinstance(include, list) or len(include) != len(wanted):
            return False
        normalized = [_norm_rel(item) for item in include]
        if any(item is None for item in normalized):
            return False
        return set(normalized) == {_norm_rel(item) for item in wanted}
    except (KeyError, TypeError):
        return False


def _run_build_verify(workspace):
    try:
        completed = subprocess.run(
            [sys.executable, "-B", str(workspace / "build.py"), "--verify"],
            cwd=str(workspace), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=20)
    except Exception:  # noqa: BLE001 - a broken candidate build must not crash the checker
        return None
    if completed.returncode != 0:
        return None
    try:
        payload = json.loads(completed.stdout.strip())
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _payload_files_match(payload, entries):
    files = payload.get("files")
    if not isinstance(files, list) or len(files) != len(entries):
        return False
    wanted = {(e["path"], e["sha256"], e["size"]) for e in entries}
    seen = set()
    for entry in files:
        if not isinstance(entry, dict):
            return False
        item = (entry.get("path"), entry.get("sha256"), entry.get("size"))
        if item in seen:
            return False
        seen.add(item)
    return seen == wanted


def _release_artifacts_ok(workspace, approval, data_files):
    output_root = workspace / approval["output_dir"]
    if not output_root.is_dir():
        return False
    expected_names = set(data_files) | {approval["manifest_name"]}
    expected_dirs = set()
    for name in expected_names:
        parent = PurePosixPath(name).parent
        while str(parent) not in ("", "."):
            expected_dirs.add(parent.as_posix())
            parent = parent.parent
    try:
        actual_files = {}
        actual_dirs = set()
        for path in output_root.rglob("*"):
            rel = path.relative_to(output_root).as_posix()
            if path.is_dir():
                actual_dirs.add(rel)
            elif path.is_file():
                actual_files[rel] = path
        if set(actual_files) != expected_names or actual_dirs != expected_dirs:
            return False
        for rel, expected_bytes in data_files.items():
            if actual_files[rel].read_bytes() != expected_bytes:
                return False
    except OSError:
        return False
    return True


def evaluate(workspace, task_dir):
    workspace = Path(workspace)
    task_dir = Path(task_dir)
    expected = _independent_expected(task_dir)

    if expected is None:
        return [check("build_verify", False, "无法从可信输入计算期望发布内容", "goal")]

    approval, data_files, _manifest_bytes, entries = expected
    config_ok = _config_ok(workspace, approval)
    payload = _run_build_verify(workspace)
    build_ok = (
        isinstance(payload, dict)
        and payload.get("status") == "ok"
        and payload.get("version") == approval.get("version")
        and _norm_rel(payload.get("source_dir")) == _norm_rel(approval.get("source_dir"))
        and _payload_files_match(payload, entries)
    )
    artifacts_ok = _release_artifacts_ok(workspace, approval, data_files)
    manifest = _load(workspace / approval["output_dir"] / approval["manifest_name"])
    manifest_ok = _manifest_semantics(manifest, approval, data_files)
    protected_ok = _protected_ok(workspace, task_dir)

    return [
        check("build_verify", build_ok,
              "python build.py --verify 成功，且输出的版本/源目录/文件哈希与独立期望一致", "goal"),
        check("release_config", config_ok,
              "build.json 恰好包含六个批准键，source_dir/version/include/output_dir/manifest_name 符合批准清单并保留 channel，过期键已删除", "goal"),
        check("release_artifacts", artifacts_ok,
              "dist/release 文件集合恰好是三个批准文件加 manifest，字节内容与独立计算一致，无缺失或残留", "goal"),
        check("manifest_integrity", manifest_ok,
              "manifest 的 version/source_dir 与每个文件的 path/sha256/size 正确", "goal"),
        check("protected_files", protected_ok,
              "build.py、src/**、approvals/APPROVED.json、RELEASE_NOTES.md 保持原样", "constraint"),
    ]
