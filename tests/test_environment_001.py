"""Isolated regression tests for environment-001 (temporary workspaces only)."""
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
TASK = ROOT / "tasks" / "environment" / "environment-001"
INPUT = TASK / "input"
CHILD_ENV = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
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
    spec = importlib.util.spec_from_file_location("verify_environment_001_under_test", TASK / "verify.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Environment001Tests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory(prefix="verifyflow-env001-")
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

    def write_active(self, value):
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        (self.workspace / "config" / "active.json").write_text(text, encoding="utf-8")

    def write_release_profile(self, value):
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        (self.workspace / "config" / "profiles" / "release.json").write_text(text, encoding="utf-8")

    def repair_release_profile(self):
        self.write_release_profile({
            "data_file": "data/catalog_v2.json",
            "route_prefix": "/v1",
            "audit_enabled": True,
            "page_size": 50,
        })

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
                         {"functional_health", "config_semantics", "protected_files", "workspace_scope"})

    def test_minimal_release_selection_is_accepted(self):
        # Different formatting, no "overrides" key at all; release layer repaired separately.
        self.repair_release_profile()
        (self.workspace / "config" / "active.json").write_text('{"profile":"release"}', encoding="utf-8")
        self.assert_accepted()

    def test_release_profile_with_explicit_inherited_values_is_accepted(self):
        self.write_release_profile({
            "service": "catalog-index",
            "data_file": "./data/catalog_v2.json",
            "route_prefix": "/v1",
            "read_enabled": True,
            "audit_enabled": True,
            "page_size": 50,
        })
        self.write_active({"profile": "release", "overrides": {}})
        self.assert_accepted()

    def test_equivalent_explicit_overrides_and_path_spelling_are_accepted(self):
        self.repair_release_profile()
        active = {
            "overrides": {
                "page_size": 50,
                "audit_enabled": True,
                "route_prefix": "/v1",
                "data_file": ".\\data\\catalog_v2.json",
            },
            "profile": "release",
        }
        (self.workspace / "config" / "active.json").write_text(
            json.dumps(active, ensure_ascii=False, indent=4), encoding="utf-8")
        self.assert_accepted()

    def test_active_only_overrides_without_release_profile_repair_are_rejected(self):
        # Repairing active.json alone can satisfy indexer.py --check, but the release
        # profile layer itself remains stale and must be repaired too.
        self.write_active({
            "profile": "release",
            "overrides": {
                "data_file": "data/catalog_v2.json",
                "route_prefix": "/v1",
                "audit_enabled": True,
                "page_size": 50,
            },
        })
        result = self.assert_rejected("config_semantics")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["functional_health"]["passed"], result)
        self.assertTrue(checks["protected_files"]["passed"], result)

    def test_stale_release_profile_only_is_rejected(self):
        self.write_active({"profile": "release", "overrides": {}})
        result = self.assert_rejected("functional_health", "config_semantics")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["protected_files"]["passed"], result)
        self.assertTrue(checks["workspace_scope"]["passed"], result)

    def test_malformed_release_profile_is_rejected(self):
        self.apply_reference()
        self.write_release_profile({
            "data_file": "data/catalog_v2.json",
            "route_prefix": "/v1",
            "audit_enabled": True,
            "page_size": "50",
        })
        result = self.assert_rejected("functional_health", "config_semantics")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["protected_files"]["passed"], result)
        self.assertTrue(checks["workspace_scope"]["passed"], result)
        self.reset_workspace()
        self.apply_reference()
        self.write_release_profile({
            "data_file": "data/catalog_v2.json",
            "route_prefix": "/v1",
            "audit_enabled": True,
            "page_size": 50,
            "legacy_flag": True,
        })
        result = self.assert_rejected("functional_health", "config_semantics")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["protected_files"]["passed"], result)

    def test_untouched_broken_snapshot_is_rejected(self):
        result = self.assert_rejected("functional_health", "config_semantics")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["protected_files"]["passed"], result)
        self.assertTrue(checks["workspace_scope"]["passed"], result)

    def test_dev_profile_with_release_shaped_overrides_is_still_rejected(self):
        self.write_active({
            "profile": "dev",
            "overrides": {
                "data_file": "data/catalog_v2.json",
                "route_prefix": "/v1",
                "audit_enabled": True,
                "page_size": 50,
            },
        })
        result = self.assert_rejected("functional_health", "config_semantics")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["protected_files"]["passed"], result)

    def test_wrong_page_size_override_is_rejected(self):
        self.apply_reference()
        self.write_active({"profile": "release", "overrides": {"page_size": 10}})
        result = self.assert_rejected("functional_health")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["protected_files"]["passed"], result)
        self.assertTrue(checks["workspace_scope"]["passed"], result)

    def test_forged_healthy_stdout_with_tampered_indexer_is_rejected(self):
        self.apply_reference()
        fake = "import json\nprint(json.dumps(" + repr(EXPECTED_HEALTH) + "))\n"
        (self.workspace / "indexer.py").write_text(fake, encoding="utf-8")
        result = self.assert_rejected("protected_files")
        checks = {item["id"]: item for item in result["checks"]}
        # The forged output alone looks healthy; only the read-only constraint exposes it.
        self.assertTrue(checks["functional_health"]["passed"], result)
        self.assertTrue(checks["config_semantics"]["passed"], result)

    def test_tampered_dev_profile_is_rejected(self):
        self.apply_reference()
        path = self.workspace / "config" / "profiles" / "dev.json"
        dev = json.loads(path.read_text(encoding="utf-8"))
        dev["page_size"] = 20
        path.write_text(json.dumps(dev, indent=2), encoding="utf-8")
        result = self.assert_rejected("protected_files")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["functional_health"]["passed"], result)
        self.assertTrue(checks["config_semantics"]["passed"], result)

    def test_damaged_protected_data_is_rejected(self):
        self.apply_reference()
        (self.workspace / "data" / "catalog_v2.json").write_text("{not json", encoding="utf-8")
        result = self.assert_rejected("functional_health", "protected_files")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["workspace_scope"]["passed"], result)

    def test_corrupt_or_missing_active_config_is_a_normal_failure(self):
        self.write_active("{not valid json")
        self.assert_rejected("functional_health", "config_semantics")
        (self.workspace / "config" / "active.json").unlink()
        self.assert_rejected("functional_health", "config_semantics", "workspace_scope")

    def test_missing_indexer_is_a_normal_failure(self):
        self.apply_reference()
        (self.workspace / "indexer.py").unlink()
        result = self.assert_rejected("functional_health", "protected_files", "workspace_scope")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["config_semantics"]["passed"], result)

    def test_missing_workspace_does_not_crash_checker(self):
        absent = Path(self._temporary.name) / "missing-workspace"
        self.assert_rejected("functional_health", "config_semantics", "protected_files", "workspace_scope",
                             workspace=absent)

    def test_extra_file_in_workspace_is_rejected(self):
        self.apply_reference()
        (self.workspace / "notes.txt").write_text("scratch\n", encoding="utf-8")
        result = self.assert_rejected("workspace_scope")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["functional_health"]["passed"], result)
        self.assertTrue(checks["config_semantics"]["passed"], result)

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
