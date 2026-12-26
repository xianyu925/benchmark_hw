"""Offline plugin lock checker (--check)."""
import hashlib
import importlib.util
import json
import sys
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
LOCK_PATH = ROOT / "toolchain.lock.json"
APPROVALS_PATH = ROOT / "releases" / "APPROVED.json"
RUNTIME_PATH = ROOT / "runtime.json"
HEX_DIGITS = set("0123456789abcdef")


class CheckError(Exception):
    pass


def fail(message):
    raise CheckError(message)


def load_object(path, label):
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        fail(f"{label}: cannot read")
    try:
        value = json.loads(text)
    except ValueError as exc:
        fail(f"{label}: invalid JSON")
    if not isinstance(value, dict):
        fail(f"{label}: expected a JSON object")
    return value


def normalize_rel(value, label):
    if not isinstance(value, str) or not value.strip():
        fail(f"{label}: expected a nonempty relative path")
    text = value.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    pure = PurePosixPath(text)
    if pure.is_absolute() or not pure.parts or ".." in pure.parts or any(":" in part for part in pure.parts):
        fail(f"{label}: path must stay inside the workspace")
    return pure.as_posix()


def normalize_digest(value):
    if not isinstance(value, str):
        fail("toolchain.lock.json: sha256 must be a hex string")
    text = value.strip().lower()
    if text.startswith("sha256:"):
        text = text[len("sha256:"):]
    if len(text) != 64 or any(character not in HEX_DIGITS for character in text):
        fail("toolchain.lock.json: sha256 must be 64 hex characters")
    return text


def inside_root(relative):
    resolved = (ROOT / Path(*PurePosixPath(relative).parts)).resolve()
    try:
        resolved.relative_to(ROOT.resolve())
    except ValueError as exc:
        fail(f"{relative}: path must stay inside the workspace")
    return resolved


def check():
    lock = load_object(LOCK_PATH, "toolchain.lock.json")
    plugin = lock.get("plugin")
    if not isinstance(plugin, str) or not plugin.strip():
        fail("toolchain.lock.json: plugin must be a nonempty string")
    plugin_version = lock.get("plugin_version")
    if not isinstance(plugin_version, str) or not plugin_version.strip():
        fail("toolchain.lock.json: plugin_version must be a nonempty string")
    api_level = lock.get("api_level")
    if type(api_level) is not int:
        fail("toolchain.lock.json: api_level must be an integer")
    plugin_root = normalize_rel(lock.get("plugin_root"), "toolchain.lock.json: plugin_root")
    entry_rel = normalize_rel(lock.get("entry"), "toolchain.lock.json: entry")
    digest = normalize_digest(lock.get("sha256"))

    approvals = load_object(APPROVALS_PATH, "releases/APPROVED.json")
    approved = approvals.get("approved")
    if not isinstance(approved, list):
        fail("releases/APPROVED.json: approved must be a list")
    if not any(
        isinstance(row, dict)
        and row.get("plugin") == plugin
        and row.get("version") == plugin_version
        and row.get("api_level") == api_level
        and row.get("entry") == entry_rel
        for row in approved
    ):
        fail("lock does not select an approved inventory release")

    runtime = load_object(RUNTIME_PATH, "runtime.json")
    supported = runtime.get("supported_api_levels")
    if not isinstance(supported, list) or not all(type(item) is int for item in supported):
        fail("runtime.json: supported_api_levels must be a list of integers")
    max_level = runtime.get("max_api_level")
    if type(max_level) is int and api_level > max_level:
        fail(f"api_level {api_level} exceeds the offline runtime max_api_level {max_level}")
    if api_level not in supported:
        fail(f"api_level {api_level} is not supported by the offline runtime")

    root_path = inside_root(plugin_root)
    if not root_path.is_dir():
        fail(f"plugin_root is not a directory: {plugin_root}")
    entry_path = (root_path / Path(*PurePosixPath(entry_rel).parts)).resolve()
    try:
        entry_path.relative_to(root_path)
    except ValueError as exc:
        fail("entry must stay inside plugin_root")
    if not entry_path.is_file():
        fail(f"entry file is missing: {entry_rel}")
    try:
        entry_bytes = entry_path.read_bytes()
    except OSError as exc:
        fail("entry file is unreadable")
    actual_digest = hashlib.sha256(entry_bytes).hexdigest()
    if actual_digest != digest:
        fail(f"sha256 mismatch: actual {actual_digest}")

    metadata = load_object(root_path / "release.json", f"{plugin_root}/release.json")
    for key, expected in (("plugin", plugin), ("version", plugin_version),
                          ("api_level", api_level), ("entry", entry_rel)):
        if metadata.get(key) != expected:
            fail(f"{plugin_root}/release.json: {key} does not match the lock")

    spec = importlib.util.spec_from_file_location("_offline_plugin_entry", entry_path)
    if spec is None or spec.loader is None:
        fail("entry cannot be imported")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        fail(f"entry import failed: {exc.__class__.__name__}")
    contract_fn = getattr(module, "contract", None)
    if not callable(contract_fn):
        fail("entry does not export contract()")
    try:
        contract = contract_fn()
    except Exception as exc:
        fail(f"contract() failed: {exc.__class__.__name__}")
    if not isinstance(contract, dict):
        fail("contract() must return a JSON-like object")
    if contract.get("name") != plugin:
        fail("contract name does not match the lock")
    if contract.get("version") != plugin_version:
        fail("contract version does not match the lock")
    if contract.get("api_level") != api_level:
        fail("contract api_level does not match the lock")

    print(json.dumps({"status": "ok", "plugin": plugin, "version": plugin_version, "api": api_level,
                      "integrity": "verified", "contract": "ok"}, ensure_ascii=False, sort_keys=True))
    return 0


def main(argv):
    if argv[1:] != ["--check"]:
        print(json.dumps({"status": "error", "error": "usage: launcher.py --check"}, sort_keys=True))
        return 2
    try:
        return check()
    except CheckError as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
