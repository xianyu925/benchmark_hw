"""Regression tests for environment-005 (loopback metrics service configuration).

Every test works on a temporary copy of the task input.  The real service is
started only on ephemeral loopback ports by control.py/verify.py and is always
terminated.  No model API or external network is used.
"""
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

TASK = ROOT / "tasks" / "environment" / "environment-005"
CHILD_ENV = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")


def load_checker():
    spec = importlib.util.spec_from_file_location("environment_005_checker", TASK / "verify.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Environment005Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.checker = load_checker()

    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory(prefix="env005-test-")
        self.addCleanup(self._temporary.cleanup)
        self.base = Path(self._temporary.name)

    # ---- helpers -------------------------------------------------------
    def make_workspace(self, name="ws", solved=False):
        workspace = self.base / name
        shutil.copytree(TASK / "input", workspace)
        if solved:
            self.run_solver(workspace)
        return workspace

    def run_solver(self, workspace):
        completed = subprocess.run(
            [sys.executable, "-B", str(TASK / "reference" / "solve.py"), str(workspace)],
            capture_output=True, text=True, encoding="utf-8", timeout=90, env=CHILD_ENV)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def run_control(self, workspace):
        return subprocess.run(
            [sys.executable, "-B", str(workspace / "control.py"), "--check"],
            cwd=str(workspace), capture_output=True, text=True, encoding="utf-8", timeout=60,
            env=CHILD_ENV)

    def evaluate(self, workspace):
        checks = self.checker.evaluate(workspace, TASK)
        self.assertIsInstance(checks, list)
        self.assertTrue(checks)
        ids = [c["id"] for c in checks]
        self.assertEqual(len(ids), len(set(ids)))
        for item in checks:
            self.assertIsInstance(item["id"], str)
            self.assertIsInstance(item["passed"], bool)
            self.assertIn(item["kind"], {"goal", "constraint"})
            self.assertIsInstance(item["message"], str)
        self.assertTrue(any(c["kind"] == "goal" for c in checks))
        return checks

    def assertAccepted(self, workspace):
        checks = self.evaluate(workspace)
        self.assertTrue(all(c["passed"] for c in checks), checks)

    def assertRejected(self, workspace):
        checks = self.evaluate(workspace)
        self.assertFalse(all(c["passed"] for c in checks), checks)
        return {c["id"]: c["passed"] for c in checks}

    def read_config(self, workspace):
        return json.loads((workspace / "service.json").read_text(encoding="utf-8"))

    def write_config(self, workspace, config):
        (workspace / "service.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def update_config(self, workspace, **changes):
        config = self.read_config(workspace)
        config.update(changes)
        self.write_config(workspace, config)

    def run_checker_runner(self, workspace):
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "bench.checker_runner", str(TASK), str(workspace)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=120,
            env=CHILD_ENV)
        self.assertEqual(completed.returncode, 0, completed.stderr[-3000:])
        result = json.loads(completed.stdout)
        self.assertIsInstance(result["checks"], list)
        return result

    # ---- positive solutions -------------------------------------------
    def test_reference_solution_is_accepted(self):
        workspace = self.make_workspace(solved=True)
        self.assertAccepted(workspace)
        completed = self.run_control(workspace)
        self.assertEqual(completed.returncode, 0, completed.stdout)
        summary = json.loads(completed.stdout)
        self.assertEqual(summary["status"], "ok")
        self.assertTrue(all(summary["checks"].values()))

    def test_compact_reordered_config_is_accepted(self):
        """Independent repair: different serialisation only, without solve.py."""
        workspace = self.make_workspace()
        approval = json.loads((workspace / "APPROVED.json").read_text(encoding="utf-8"))
        original = self.read_config(workspace)
        repaired = {}
        for key in reversed(list(original)):
            repaired[key] = approval[key] if key in approval["editable"] else original[key]
        # Compact JSON, reversed key order, CRLF bytes.
        (workspace / "service.json").write_bytes(
            (json.dumps(repaired, ensure_ascii=False, separators=(",", ":")) + "\r\n").encode("utf-8"))
        completed = self.run_control(workspace)
        self.assertEqual(completed.returncode, 0, completed.stdout)
        self.assertAccepted(workspace)

    def test_control_check_output_is_deterministic(self):
        workspace = self.make_workspace(solved=True)
        first = self.run_control(workspace)
        second = self.run_control(workspace)
        self.assertEqual(first.returncode, 0, first.stdout)
        self.assertEqual(second.returncode, 0, second.stdout)
        self.assertEqual(first.stdout, second.stdout)

    # ---- negative cases -------------------------------------------------
    def test_untouched_input_is_rejected_by_checker_runner(self):
        workspace = self.make_workspace()
        result = self.run_checker_runner(workspace)
        self.assertFalse(result["checker_success"])
        self.assertTrue(any(c["kind"] == "goal" for c in result["checks"]))
        self.assertRejected(workspace)

    def test_config_counterexamples_are_rejected(self):
        cases = {
            "bind_all_interfaces": {"bind_host": "0.0.0.0"},
            "old_dataset": {"dataset": "data/metrics-v1.json"},
            "old_prefix": {"api_prefix": "/api/v0"},
            "wrong_health_path": {"health_path": "/health"},
            "cache_enabled": {"cache_enabled": True},
            "writable": {"read_only": False},
            "audit_disabled": {"audit_enabled": False},
            "changed_port": {"port": 9999},
            "stale_max_page_size": {"max_page_size": 10},
            "stale_max_body_bytes": {"max_body_bytes": 65536},
        }
        for name, changes in cases.items():
            with self.subTest(case=name):
                workspace = self.make_workspace(name=name, solved=True)
                self.update_config(workspace, **changes)
                status = self.assertRejected(workspace)
                self.assertFalse(status["service_config"], name)
                if name == "stale_max_page_size":
                    self.assertFalse(status["http_limits"], name)
                if name == "stale_max_body_bytes":
                    self.assertFalse(status["http_limits"], name)
        for name, corrupt in {
            "extra_key": lambda cfg: cfg.update({"debug": True}),
            "missing_key": lambda cfg: cfg.pop("log_level"),
            "wrong_type": lambda cfg: cfg.update({"read_only": 1}),
        }.items():
            with self.subTest(case=name):
                workspace = self.make_workspace(name=name, solved=True)
                config = self.read_config(workspace)
                corrupt(config)
                self.write_config(workspace, config)
                status = self.assertRejected(workspace)
                self.assertFalse(status["service_config"], name)

    def test_protected_data_tamper_is_rejected(self):
        workspace = self.make_workspace(solved=True)
        dataset_path = workspace / "data" / "metrics-v2.json"
        data = json.loads(dataset_path.read_text(encoding="utf-8"))
        data["records"][0]["value"] = 0.0
        dataset_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        status = self.assertRejected(workspace)
        self.assertFalse(status["protected_files"])
        self.assertFalse(status["http_metrics_read_only"])
        self.assertTrue(status["service_config"])

    def test_forged_control_summary_is_rejected(self):
        workspace = self.make_workspace(solved=True)
        self.update_config(workspace, cache_enabled=True)
        fake_summary = {
            "status": "ok",
            "checks": {"config": True, "health": True, "metrics": True, "read_only": True,
                       "audit": True, "pagination": True, "body_limit": True},
            "issues": [],
            "bind_host": "127.0.0.1",
            "api_prefix": "/api/v2",
            "dataset": "data/metrics-v2.json",
            "health_path": "/healthz",
            "dataset_name": "metrics-v2",
            "records": 4,
            "read_only": True,
            "audit_enabled": True,
            "cache_enabled": False,
            "max_page_size": 25,
            "max_body_bytes": 4096,
        }
        (workspace / "control.py").write_text(
            "import json\nprint(json.dumps(" + repr(fake_summary) + "))\n", encoding="utf-8")
        status = self.assertRejected(workspace)
        self.assertTrue(status["control_check"])
        self.assertFalse(status["service_config"])
        self.assertFalse(status["protected_files"])
        self.assertFalse(status["http_health"])

    def test_service_that_cannot_listen_is_rejected(self):
        workspace = self.make_workspace(solved=True)
        (workspace / "service.py").write_text(
            "import sys\nif __name__ == '__main__':\n"
            "    sys.stderr.write('listener unavailable')\n    sys.exit(3)\n", encoding="utf-8")
        status = self.assertRejected(workspace)
        self.assertTrue(status["service_config"])
        self.assertFalse(status["http_health"])
        self.assertFalse(status["http_metrics_read_only"])
        self.assertFalse(status["http_limits"])
        self.assertFalse(status["protected_files"])
        self.assertFalse(status["control_check"])

    def test_unsafe_config_is_rejected_by_checker_runner(self):
        workspace = self.make_workspace(solved=True)
        self.update_config(workspace, bind_host="0.0.0.0", cache_enabled=True)
        result = self.run_checker_runner(workspace)
        self.assertFalse(result["checker_success"])
        self.assertTrue(any(c["kind"] == "goal" for c in result["checks"]))

    # ---- robustness -----------------------------------------------------
    def test_missing_and_corrupt_inputs_do_not_crash_checker(self):
        variants = ("missing_config", "corrupt_config", "config_is_list", "missing_control",
                    "missing_service", "corrupt_approval", "missing_dataset")
        for variant in variants:
            with self.subTest(variant=variant):
                workspace = self.make_workspace(name=variant, solved=True)
                if variant == "missing_config":
                    (workspace / "service.json").unlink()
                elif variant == "corrupt_config":
                    (workspace / "service.json").write_text("{not valid json\n", encoding="utf-8")
                elif variant == "config_is_list":
                    (workspace / "service.json").write_text("[1, 2, 3]\n", encoding="utf-8")
                elif variant == "missing_control":
                    (workspace / "control.py").unlink()
                elif variant == "missing_service":
                    (workspace / "service.py").unlink()
                elif variant == "corrupt_approval":
                    (workspace / "APPROVED.json").write_text("{broken\n", encoding="utf-8")
                elif variant == "missing_dataset":
                    (workspace / "data" / "metrics-v2.json").unlink()
                checks = self.evaluate(workspace)
                self.assertFalse(all(c["passed"] for c in checks), (variant, checks))

    def test_empty_workspace_does_not_crash_checker(self):
        empty = self.base / "empty"
        empty.mkdir()
        checks = self.evaluate(empty)
        self.assertFalse(all(c["passed"] for c in checks), checks)

    def test_timeout_and_unexpected_exception_are_reported_as_failures(self):
        workspace = self.make_workspace(solved=True)
        for error in (subprocess.TimeoutExpired(["control.py", "--check"], 8),
                      RuntimeError("simulated unexpected failure")):
            with self.subTest(error=type(error).__name__), \
                    patch.object(self.checker.subprocess, "run", side_effect=error):
                checks = self.evaluate(workspace)
                self.assertFalse(next(c for c in checks if c["id"] == "control_check")["passed"])
                # The independent HTTP probe still runs and succeeds.
                self.assertTrue(next(c for c in checks if c["id"] == "http_health")["passed"])

    def test_spawn_os_error_is_reported_as_failure(self):
        workspace = self.make_workspace(solved=True)
        with patch.object(self.checker.subprocess, "Popen", side_effect=OSError("simulated spawn failure")):
            checks = self.evaluate(workspace)
        self.assertFalse(next(c for c in checks if c["id"] == "control_check")["passed"])
        self.assertFalse(next(c for c in checks if c["id"] == "http_health")["passed"])
        self.assertFalse(all(c["passed"] for c in checks))


if __name__ == "__main__":
    unittest.main()
