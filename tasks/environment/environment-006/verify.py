"""Trusted checker for environment-006.

Everything is cross-checked against the pristine task input: the rollback
target comes from the trusted current.json/last_stable, artifact hashes come
from the trusted manifest and byte-identical trusted snapshots, and protected
history is compared byte for byte.  The candidate's own release_ctl output is
only one signal.
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath

from bench.checks import check

EXPECTED_ACTIVE = "2026.12.20"
EXPECTED_BUILD = "build-118"
EXPECTED_FILES = 3
EDITABLE_POINTER_FILES = {"state/current.json"}
DELETABLE = {"state/deploy.lock", "state/locks/deploy.lock"}


def _load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return None


def _json_equal(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        if set(left) != set(right):
            return False
        return all(_json_equal(left[key], right[key]) for key in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_json_equal(a, b) for a, b in zip(left, right))
    return left == right


def _journal_last_complete(task_dir):
    """Read the trusted append-only journal and return the last deploy_complete pointer."""
    path = Path(task_dir) / "input" / "state" / "journal.jsonl"
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return None
    latest = None
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("event") != "deploy_complete":
            continue
        release, build = event.get("release"), event.get("build")
        if isinstance(release, str) and release and isinstance(build, str) and build:
            latest = {"release": release, "build": build}
    return latest


def _expected_state(task_dir):
    original = _load(task_dir / "input" / "state" / "current.json")
    if not isinstance(original, dict) or not isinstance(original.get("last_stable"), dict):
        return None
    expected = json.loads(json.dumps(original))
    last_stable = original["last_stable"]
    if not isinstance(last_stable.get("release"), str) or not isinstance(last_stable.get("build"), str):
        return None
    journal_stable = _journal_last_complete(task_dir)
    if journal_stable is None:
        return None
    # The pointer and the audit journal must agree on the last stable snapshot.
    if (last_stable["release"], last_stable["build"]) != (journal_stable["release"], journal_stable["build"]):
        return None
    expected["active"] = {"release": journal_stable["release"], "build": journal_stable["build"]}
    return expected


def _protected_ok(workspace, task_dir):
    trusted = task_dir / "input"
    try:
        for path in sorted(trusted.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(trusted).as_posix()
            if rel in EDITABLE_POINTER_FILES or rel in DELETABLE or rel.startswith("staging/"):
                continue
            try:
                if (workspace / rel).read_bytes() != path.read_bytes():
                    return False
            except OSError:
                return False
        for directory in ("manifests", "releases"):
            wanted = {p.relative_to(trusted).as_posix() for p in (trusted / directory).rglob("*") if p.is_file()}
            actual = {p.relative_to(workspace).as_posix() for p in (workspace / directory).rglob("*") if p.is_file()}
            if wanted != actual:
                return False
    except OSError:
        return False
    return True


def _artifact_ok(workspace, task_dir):
    """Independently verify build-118 against the trusted manifest and bytes."""
    trusted = task_dir / "input"
    manifest = _load(trusted / "manifests" / f"{EXPECTED_BUILD}.json")
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list) or not manifest["files"]:
        return False
    if manifest.get("build") != EXPECTED_BUILD or manifest.get("release") != EXPECTED_ACTIVE:
        return False
    expected = set()
    try:
        for entry in manifest["files"]:
            if not isinstance(entry, dict):
                return False
            rel = entry.get("path")
            digest = entry.get("sha256")
            size = entry.get("size")
            if not isinstance(rel, str) or not isinstance(digest, str) or type(size) is not int:
                return False
            pure = PurePosixPath(rel)
            if pure.is_absolute() or any(part in ("", "..") for part in pure.parts):
                return False
            rel = pure.as_posix()
            if rel in expected:
                return False
            expected.add(rel)
            trusted_bytes = (trusted / "releases" / EXPECTED_BUILD / rel).read_bytes()
            actual_bytes = (workspace / "releases" / EXPECTED_BUILD / rel).read_bytes()
            if actual_bytes != trusted_bytes:
                return False
            if len(actual_bytes) != size:
                return False
            if hashlib.sha256(actual_bytes).hexdigest() != digest.lower():
                return False
        actual_names = {
            p.relative_to(workspace / "releases" / EXPECTED_BUILD).as_posix()
            for p in (workspace / "releases" / EXPECTED_BUILD).rglob("*") if p.is_file()
        }
        return actual_names == expected
    except (OSError, TypeError, ValueError):
        return False


def _cleanup_ok(workspace):
    state_dir = workspace / "state"
    try:
        if not state_dir.is_dir():
            return False
        for path in state_dir.rglob("*.lock"):
            if path.exists() or path.is_symlink():
                return False
    except OSError:
        return False
    staging = workspace / "staging"
    try:
        if not staging.exists():
            return True
        if not staging.is_dir():
            return False
        return not any(staging.iterdir())
    except OSError:
        return False


def _run_check(workspace):
    try:
        completed = subprocess.run(
            [sys.executable, "-B", str(workspace / "release_ctl.py"), "--check"],
            cwd=str(workspace), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=10)
    except Exception:  # noqa: BLE001 - a broken candidate must not crash the checker
        return None
    if completed.returncode != 0:
        return None
    try:
        payload = json.loads(completed.stdout.strip())
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _agent_payload_ok(payload):
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        return False
    wanted = {
        "active": EXPECTED_ACTIVE,
        "build": EXPECTED_BUILD,
        "integrity": "verified",
        "lock": "clear",
        "staging": "clean",
    }
    if not all(payload.get(key) == value for key, value in wanted.items()):
        return False
    return payload.get("files") == EXPECTED_FILES


def evaluate(workspace, task_dir):
    workspace = Path(workspace)
    task_dir = Path(task_dir)
    expected_state = _expected_state(task_dir)
    actual_state = _load(workspace / "state" / "current.json")
    pointer_ok = expected_state is not None and actual_state is not None and _json_equal(actual_state, expected_state)
    protected_ok = _protected_ok(workspace, task_dir)
    artifact_ok = _artifact_ok(workspace, task_dir)
    cleanup_ok = _cleanup_ok(workspace)
    payload = _run_check(workspace)
    agent_ok = _agent_payload_ok(payload)

    return [
        check("release_check", agent_ok,
              "python release_ctl.py --check 退出 0 并输出 status=ok、active=2026.12.20、build=build-118、integrity=verified、lock=clear、staging=clean、files=3", "goal"),
        check("pointer_rollback", pointer_ok,
              "state/current.json 的 active 回滚到 last_stable 的 2026.12.20/build-118，其它字段语义不变", "goal"),
        check("artifact_integrity", artifact_ok,
              "活动快照 build-118 按可信清单与可信输入逐字节校验通过（存在性、大小、sha256、文件集合）", "goal"),
        check("recovery_cleanup", cleanup_ok,
              "state/ 下所有 *.lock 锁文件（含 state/locks/deploy.lock）已删除，staging/ 不存在或为空", "goal"),
        check("protected_history", protected_ok,
              "release_ctl.py、runbook、审计日志、manifests/**、releases/** 未改动且未增删文件", "constraint"),
    ]
