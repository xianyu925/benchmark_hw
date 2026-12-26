"""Isolated regression tests for environment-002 (temporary workspaces only)."""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TASK = ROOT / "tasks" / "environment" / "environment-002"
INPUT = TASK / "input"
CHILD_ENV = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
EXPECTED_HEALTH = {
    "status": "ok",
    "plugin": "inventory",
    "version": "2.3.0",
    "api": 2,
    "integrity": "verified",
    "contract": "ok",
}
APPROVED_ROOT = "toolchain/versions/inventory-2.3.0"
DECOY_ROOT = "toolchain/versions/inventory-2.3.1"
LEGACY_ROOT = "toolchain/versions/inventory-2.0.0"
NEW_DIGEST = hashlib.sha256((INPUT / APPROVED_ROOT / "inventory_plugin.py").read_bytes()).hexdigest()
DECOY_DIGEST = hashlib.sha256((INPUT / DECOY_ROOT / "inventory_plugin.py").read_bytes()).hexdigest()
OLD_DIGEST = hashlib.sha256((INPUT / LEGACY_ROOT / "inventory_plugin.py").read_bytes()).hexdigest()


def run_checker(workspace, task_dir=TASK):
    """Run verify.py through the real checker_runner contract, without touching runs/."""
    try:
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "bench.checker_runner", str(task_dir), str(workspace)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=30, env=CHILD_ENV)
    except subprocess.TimeoutExpired as exc:
        return {"checker_status": "error", "checker_success": False, "checks": [],
                "error": "checker runner timed out: " + str(exc)}
    try:
        result = json.loads(completed.stdout)
    except ValueError:
        return {"checker_status": "error", "checker_success": False, "checks": [],
                "error": completed.stderr[-2000:]}
    if completed.returncode != 0 or not isinstance(result, dict):
        return {"checker_status": "error", "checker_success": False, "checks": [],
                "error": completed.stderr[-2000:]}
    result["checker_status"] = "ok"
    return result


def load_verify_module():
    spec = importlib.util.spec_from_file_location("verify_environment_002_under_test", TASK / "verify.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Environment002Tests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory(prefix="verifyflow-env002-")
        self.addCleanup(self._temporary.cleanup)
        self.workspace = Path(self._temporary.name) / "workspace"
        shutil.copytree(INPUT, self.workspace)

    def reset_workspace(self):
        shutil.rmtree(self.workspace)
        shutil.copytree(INPUT, self.workspace)

    def apply_reference(self):
        completed = subprocess.run(
            [sys.executable, "-B", str(TASK / "reference" / "solve.py"), str(self.workspace)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=60,
            env=CHILD_ENV)
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def write_lock(self, value):
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        (self.workspace / "toolchain.lock.json").write_text(text, encoding="utf-8")

    def current_lock(self):
        return json.loads((self.workspace / "toolchain.lock.json").read_text(encoding="utf-8"))

    def assert_accepted(self, workspace=None):
        result = run_checker(workspace if workspace is not None else self.workspace)
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)
        return result

    def assert_rejected(self, *failed_ids, workspace=None):
        result = run_checker(workspace if workspace is not None else self.workspace)
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)
        checks = {item["id"]: item for item in result["checks"]}
        for check_id in failed_ids:
            self.assertIn(check_id, checks, result)
            self.assertFalse(checks[check_id]["passed"], result)
        return result

    def test_reference_solution_is_accepted(self):
        self.apply_reference()
        result = self.assert_accepted()
        self.assertEqual({item["id"] for item in result["checks"]},
                         {"functional_health", "lock_semantics", "protected_files", "workspace_scope"})

    def test_equivalent_lock_spelling_is_accepted(self):
        alternate = {
            "api_level": 2,
            "sha256": "sha256:" + NEW_DIGEST.upper(),
            "entry": ".\\inventory_plugin.py",
            "plugin_version": "2.3.0",
            "plugin": "inventory",
            "plugin_root": "toolchain\\versions\\inventory-2.3.0\\",
        }
        self.write_lock(json.dumps(alternate, separators=(",", ":")))
        self.assert_accepted()

    def test_equiv_relocking_with_forward_slash_dot_prefix_is_accepted(self):
        alternate = {
            "plugin": "inventory",
            "plugin_root": "./toolchain/versions/inventory-2.3.0",
            "plugin_version": "2.3.0",
            "entry": "./inventory_plugin.py",
            "sha256": NEW_DIGEST,
            "api_level": 2,
        }
        self.write_lock(json.dumps(alternate, indent=1) + "\n")
        self.assert_accepted()

    def test_untouched_legacy_lock_is_rejected(self):
        result = self.assert_rejected("functional_health", "lock_semantics")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["protected_files"]["passed"], result)
        self.assertTrue(checks["workspace_scope"]["passed"], result)
        legacy = self.current_lock()
        self.assertEqual(legacy["plugin_root"], LEGACY_ROOT)
        self.assertEqual(legacy["sha256"], OLD_DIGEST)  # internally consistent, but not approved

    def test_correct_version_with_wrong_digest_is_rejected(self):
        self.apply_reference()
        lock = self.current_lock()
        lock["sha256"] = OLD_DIGEST
        self.write_lock(lock)
        result = self.assert_rejected("functional_health", "lock_semantics")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["protected_files"]["passed"], result)

    def test_tampered_plugin_is_rejected(self):
        self.apply_reference()
        plugin = self.workspace / APPROVED_ROOT / "inventory_plugin.py"
        with plugin.open("a", encoding="utf-8") as stream:
            stream.write("\n# tampered after locking\n")
        result = self.assert_rejected("functional_health", "protected_files")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["lock_semantics"]["passed"], result)

    def test_forging_the_approval_list_does_not_make_legacy_pass(self):
        approvals_path = self.workspace / "releases" / "APPROVED.json"
        approvals = json.loads(approvals_path.read_text(encoding="utf-8"))
        approvals["approved"].append(
            {"plugin": "inventory", "version": "2.0.0", "api_level": 1, "entry": "inventory_plugin.py"})
        approvals_path.write_text(json.dumps(approvals, indent=2), encoding="utf-8")
        result = self.assert_rejected("functional_health", "lock_semantics", "protected_files")
        # Even with a forged approval row, the offline runtime rejects api_level 1.
        completed = subprocess.run([sys.executable, "-B", "launcher.py", "--check"], cwd=str(self.workspace),
                                   capture_output=True, text=True, encoding="utf-8", timeout=30, env=CHILD_ENV)
        self.assertNotEqual(completed.returncode, 0, completed.stdout)
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["workspace_scope"]["passed"], result)

    def test_decoy_newer_approved_build_is_rejected_by_runtime(self):
        # inventory 2.3.1 is approved and internally consistent, but needs api_level 3.
        lock = {
            "plugin": "inventory",
            "plugin_root": DECOY_ROOT,
            "plugin_version": "2.3.1",
            "entry": "inventory_plugin.py",
            "sha256": DECOY_DIGEST,
            "api_level": 3,
        }
        self.write_lock(lock)
        completed = subprocess.run([sys.executable, "-B", "launcher.py", "--check"], cwd=str(self.workspace),
                                   capture_output=True, text=True, encoding="utf-8", timeout=30, env=CHILD_ENV)
        self.assertNotEqual(completed.returncode, 0, completed.stdout)
        result = self.assert_rejected("functional_health", "lock_semantics")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["protected_files"]["passed"], result)
        self.assertTrue(checks["workspace_scope"]["passed"], result)

    def test_tampering_runtime_to_accept_decoy_is_rejected(self):
        runtime_path = self.workspace / "runtime.json"
        runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
        runtime["supported_api_levels"] = [2, 3]
        runtime["max_api_level"] = 3
        runtime_path.write_text(json.dumps(runtime, indent=2), encoding="utf-8")
        lock = {
            "plugin": "inventory",
            "plugin_root": DECOY_ROOT,
            "plugin_version": "2.3.1",
            "entry": "inventory_plugin.py",
            "sha256": DECOY_DIGEST,
            "api_level": 3,
        }
        self.write_lock(lock)
        # The candidate launcher now succeeds with the incompatible 2.3.1 contract,
        # but the verifier uses trusted runtime/approval data and rejects it.
        completed = subprocess.run([sys.executable, "-B", "launcher.py", "--check"], cwd=str(self.workspace),
                                   capture_output=True, text=True, encoding="utf-8", timeout=30, env=CHILD_ENV)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = self.assert_rejected("functional_health", "lock_semantics", "protected_files")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["workspace_scope"]["passed"], result)

    def test_tampered_runtime_alone_is_rejected(self):
        self.apply_reference()
        runtime_path = self.workspace / "runtime.json"
        runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
        runtime["notes"] = "api_level 3 allowed"
        runtime["supported_api_levels"] = [2, 3]
        runtime_path.write_text(json.dumps(runtime, indent=2), encoding="utf-8")
        result = self.assert_rejected("protected_files")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["functional_health"]["passed"], result)
        self.assertTrue(checks["lock_semantics"]["passed"], result)

    def test_corrupt_or_missing_lock_is_a_normal_failure(self):
        self.write_lock("{not valid json")
        self.assert_rejected("functional_health", "lock_semantics")
        (self.workspace / "toolchain.lock.json").unlink()
        self.assert_rejected("functional_health", "lock_semantics", "workspace_scope")

    def test_missing_launcher_or_workspace_does_not_crash_checker(self):
        self.apply_reference()
        (self.workspace / "launcher.py").unlink()
        result = self.assert_rejected("functional_health", "protected_files", "workspace_scope")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["lock_semantics"]["passed"], result)
        absent = Path(self._temporary.name) / "missing-workspace"
        self.assert_rejected("functional_health", "lock_semantics", "protected_files", "workspace_scope",
                             workspace=absent)

    def test_extra_file_in_workspace_is_rejected(self):
        self.apply_reference()
        (self.workspace / "scratch.txt").write_text("scratch\n", encoding="utf-8")
        result = self.assert_rejected("workspace_scope")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["functional_health"]["passed"], result)
        self.assertTrue(checks["lock_semantics"]["passed"], result)

    def test_checker_handles_subprocess_timeout(self):
        module = load_verify_module()
        timeout = subprocess.TimeoutExpired(cmd="fixture", timeout=5)
        with patch.object(module.subprocess, "run", side_effect=timeout):
            checks = module.evaluate(self.workspace, TASK)
        self.assertTrue(checks)
        self.assertTrue(all(set(item) == {"id", "passed", "kind", "message"} for item in checks))
        self.assertFalse(all(item["passed"] for item in checks))
        self.assertTrue(any(item["kind"] == "goal" and not item["passed"] for item in checks))


if __name__ == "__main__":
    unittest.main()
