#!/usr/bin/env python3
"""Release pointer and snapshot health checker (trusted; do not edit).

``python release_ctl.py --check`` prints one deterministic JSON summary and
exits 0 only when:

* ``state/current.json`` has valid ``active`` and ``last_stable`` pointers and
  ``active`` equals ``last_stable`` (the rollback landed);
* the active snapshot verifies against its manifest (sha256, size, file set);
* no stale deploy lock remains anywhere under ``state/`` (any ``*.lock`` file,
  including ``state/deploy.lock`` and ``state/locks/deploy.lock``);
* ``staging/`` holds no unfinished entries.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
SHA256 = re.compile(r"[0-9a-fA-F]{64}\Z")


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return None


def _safe_name(value):
    return isinstance(value, str) and SAFE_NAME.fullmatch(value) is not None


def _rel_path(value):
    if not isinstance(value, str) or not value:
        return None
    path = PurePosixPath(value.replace("\\", "/"))
    if not path.parts or any(part in ("", "..") for part in path.parts):
        return None
    return path.as_posix()


def _pointer_ok(pointer):
    return (isinstance(pointer, dict) and _safe_name(pointer.get("build"))
            and isinstance(pointer.get("release"), str) and bool(pointer.get("release")))


def _snapshot_issues(release_dir, manifest, release, build):
    issues = []
    if not isinstance(manifest, dict):
        return ["manifest for active build is missing or not valid JSON"]
    if manifest.get("build") != build:
        issues.append("manifest build does not match active build")
    if manifest.get("release") != release:
        issues.append("manifest release does not match active release")
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        issues.append("manifest files must be a non-empty list")
        return issues
    expected = set()
    for entry in entries:
        if not isinstance(entry, dict):
            issues.append("manifest contains a non-object file entry")
            continue
        rel = _rel_path(entry.get("path"))
        if rel is None or rel in expected:
            issues.append(f"manifest has an invalid or duplicate path: {entry.get('path')!r}")
            continue
        expected.add(rel)
        digest = entry.get("sha256")
        size = entry.get("size")
        if not isinstance(digest, str) or SHA256.fullmatch(digest) is None or type(size) is not int or size < 0:
            issues.append(f"manifest entry is malformed: {rel}")
            continue
        try:
            data = release_dir.joinpath(*PurePosixPath(rel).parts).read_bytes()
        except OSError:
            issues.append(f"release file missing or unreadable: {rel}")
            continue
        if len(data) != size:
            issues.append(f"size mismatch: {rel}")
        if hashlib.sha256(data).hexdigest() != digest.lower():
            issues.append(f"sha256 mismatch: {rel}")
    actual = set()
    if not release_dir.is_dir():
        issues.append(f"release snapshot directory is missing: {release_dir.name}")
    else:
        try:
            actual = {path.relative_to(release_dir).as_posix()
                      for path in release_dir.rglob("*") if path.is_file()}
        except OSError:
            issues.append("cannot list release snapshot directory")
    for rel in sorted(actual - expected):
        issues.append(f"unexpected file in release snapshot: {rel}")
    for rel in sorted(expected - actual):
        issues.append(f"release file missing: {rel}")
    return issues


def run_check():
    issues = []
    summary = {"status": "error", "active": None, "build": None,
               "integrity": "unknown", "lock": "unknown", "staging": "unknown"}
    state = _read_json(ROOT / "state" / "current.json")
    active = last_stable = None
    if not isinstance(state, dict):
        issues.append("state/current.json is missing or not valid JSON")
    else:
        active = state.get("active")
        last_stable = state.get("last_stable")
        if not _pointer_ok(active):
            issues.append("active pointer must contain a valid release and build")
        if not _pointer_ok(last_stable):
            issues.append("last_stable pointer must contain a valid release and build")

    active_ok = _pointer_ok(active)
    if active_ok:
        build = active["build"]
        release = active["release"]
        summary["active"] = release
        summary["build"] = build
        if _pointer_ok(last_stable) and (release, build) != (last_stable["release"], last_stable["build"]):
            issues.append("active pointer does not match last_stable")
        manifest = _read_json(ROOT / "manifests" / (build + ".json"))
        snapshot_issues = _snapshot_issues(ROOT / "releases" / build, manifest, release, build)
        issues.extend(snapshot_issues)
        summary["integrity"] = "verified" if not snapshot_issues else "failed"
        if isinstance(manifest, dict) and isinstance(manifest.get("files"), list):
            summary["files"] = len(manifest["files"])
    else:
        summary["integrity"] = "failed"

    state_dir = ROOT / "state"
    lock_files = []
    try:
        if state_dir.is_dir():
            lock_files = sorted(
                path.relative_to(ROOT).as_posix()
                for path in state_dir.rglob("*.lock")
                if path.is_file() or path.is_symlink()
            )
    except OSError:
        issues.append("cannot scan state directory for deploy locks")
        lock_files = ["state/*.lock"]
    lock_present = bool(lock_files)
    summary["lock"] = "present" if lock_present else "clear"
    for rel in lock_files:
        issues.append(f"stale deploy lock is present: {rel}")

    staging = ROOT / "staging"
    dirty = False
    if staging.exists() and not staging.is_dir():
        dirty = True
    elif staging.is_dir():
        try:
            dirty = any(staging.iterdir())
        except OSError:
            dirty = True
    summary["staging"] = "dirty" if dirty else "clean"
    if dirty:
        issues.append("staging contains unfinished entries")

    issues = list(dict.fromkeys(issues))
    if issues:
        summary["issues"] = issues
    else:
        summary["status"] = "ok"
    return summary, 0 if not issues else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description="Release snapshot health checker")
    parser.add_argument("--check", action="store_true", required=True, help="check the active release state")
    parser.parse_args(argv)
    summary, code = run_check()
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return code


if __name__ == "__main__":
    sys.exit(main())
