"""Isolated regression tests for environment-003 (temporary workspaces only)."""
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
TASK = ROOT / "tasks" / "environment" / "environment-003"
INPUT = TASK / "input"
CHILD_ENV = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
EXPECTED_HEALTH = {
    "status": "ok",
    "runtime": "ready",
    "queue": "state/queue",
    "output_dir": "state/results",
    "jobs": 5,
    "completed": 5,
    "results": 5,
    "checkpoint": "consistent",
    "lock": "clear",
    "temp": "clear",
}
CHECK_IDS = {
    "functional_health", "result_files", "result_contents", "checkpoint_committed",
    "cleanup", "runtime_semantics", "protected_files", "workspace_scope",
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


def run_pipeline(workspace, flag):
    return subprocess.run(
        [sys.executable, "-B", "pipeline.py", flag], cwd=str(workspace),
        capture_output=True, text=True, encoding="utf-8", timeout=30, env=CHILD_ENV)


def load_verify_module():
    spec = importlib.util.spec_from_file_location("verify_environment_003_under_test", TASK / "verify.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Environment003Tests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory(prefix="verifyflow-env003-")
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
        self.assertEqual({item["id"] for item in result["checks"]}, CHECK_IDS)

    def test_independent_repair_with_different_order_and_path_spelling_is_accepted(self):
        runtime_path = self.workspace / "runtime.json"
        runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
        runtime["status"] = "ready"
        runtime["max_concurrency"] = 4
        runtime["output_dir"] = ".\\state\\results"
        runtime["queue_dir"] = "./state/queue"
        runtime_path.write_text(json.dumps(runtime, separators=(",", ":")), encoding="utf-8")
        (self.workspace / "state" / "worker.lock").unlink()
        (self.workspace / "state" / "checkpoint.tmp").unlink()
        # Another legitimate repair: drop every old result and let --run rebuild them.
        shutil.rmtree(self.workspace / "state" / "results")
        first = run_pipeline(self.workspace, "--run")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        first_results = {path.name: path.read_bytes()
                         for path in (self.workspace / "state" / "results").glob("*.json")}
        second = run_pipeline(self.workspace, "--run")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        second_results = {path.name: path.read_bytes()
                          for path in (self.workspace / "state" / "results").glob("*.json")}
        self.assertEqual(first_results, second_results)  # idempotent result bytes
        checkpoint = json.loads((self.workspace / "state" / "checkpoint.json").read_text(encoding="utf-8"))
        self.assertEqual(checkpoint["generation"], 9)  # two runs, starting from generation 7
        self.assert_accepted()

    def test_reformatted_results_and_reordered_completed_list_are_accepted(self):
        self.apply_reference()
        result_path = self.workspace / "state" / "results" / "job-002.json"
        data = json.loads(result_path.read_text(encoding="utf-8"))
        result_path.write_text(
            json.dumps({key: data[key] for key in reversed(list(data))}, separators=(",", ":")),
            encoding="utf-8")
        checkpoint_path = self.workspace / "state" / "checkpoint.json"
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        checkpoint["completed"] = list(reversed(checkpoint["completed"]))
        checkpoint_path.write_text(json.dumps(checkpoint, separators=(",", ":")), encoding="utf-8")
        self.assert_accepted()

    def test_untouched_broken_snapshot_is_rejected(self):
        result = self.assert_rejected(
            "functional_health", "result_files", "result_contents",
            "checkpoint_committed", "cleanup", "runtime_semantics")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["protected_files"]["passed"], result)
        self.assertTrue(checks["workspace_scope"]["passed"], result)

    def test_tampered_result_content_is_rejected(self):
        self.apply_reference()
        path = self.workspace / "state" / "results" / "job-002.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["total_quantity"] = 999
        path.write_text(json.dumps(data), encoding="utf-8")
        result = self.assert_rejected("functional_health", "result_contents")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["result_files"]["passed"], result)
        self.assertTrue(checks["protected_files"]["passed"], result)

    def test_forged_health_output_with_broken_state_is_rejected(self):
        fake = "import json\nprint(json.dumps(" + repr(EXPECTED_HEALTH) + "))\n"
        (self.workspace / "pipeline.py").write_text(fake, encoding="utf-8")
        result = self.assert_rejected(
            "result_files", "result_contents", "checkpoint_committed",
            "cleanup", "runtime_semantics", "protected_files")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["functional_health"]["passed"], result)

    def test_nested_archive_and_temp_residue_are_rejected(self):
        self.apply_reference()
        archive = self.workspace / "state" / "results" / "archive"
        archive.mkdir()
        (archive / "job-000.json").write_text('{"job_id": "job-000"}\n', encoding="utf-8")
        result = self.assert_rejected("functional_health", "result_files")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["protected_files"]["passed"], result)
        self.assertTrue(checks["workspace_scope"]["passed"], result)

        self.reset_workspace()
        self.apply_reference()
        nested = self.workspace / "state" / "results" / "archive" / "nested"
        nested.mkdir(parents=True)
        (nested / "leftover.tmp").write_text("interrupted\n", encoding="utf-8")
        result = self.assert_rejected("functional_health", "result_files", "cleanup")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["protected_files"]["passed"], result)

    def test_fifth_job_result_is_required_and_computed(self):
        self.apply_reference()
        result_path = self.workspace / "state" / "results" / "job-005.json"
        data = json.loads(result_path.read_text(encoding="utf-8"))
        self.assertEqual(data["job_id"], "job-005")
        self.assertEqual(data["label"], "cycle-count")
        self.assertEqual(data["items"], [
            {"name": "seal kit", "quantity": 2},
            {"name": "valve", "quantity": 1},
            {"name": "valve", "quantity": 3},
        ])
        self.assertEqual(data["item_count"], 3)
        self.assertEqual(data["total_quantity"], 6)
        result_path.unlink()
        result = self.assert_rejected("functional_health", "result_files", "result_contents")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["cleanup"]["passed"], result)

    def test_partial_processing_is_rejected(self):
        self.apply_reference()
        (self.workspace / "state" / "results" / "job-004.json").unlink()
        checkpoint_path = self.workspace / "state" / "checkpoint.json"
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        checkpoint["completed"] = ["job-001", "job-002", "job-003"]
        checkpoint_path.write_text(json.dumps(checkpoint, indent=2), encoding="utf-8")
        result = self.assert_rejected("functional_health", "result_files", "result_contents",
                                      "checkpoint_committed")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["cleanup"]["passed"], result)
        self.assertTrue(checks["protected_files"]["passed"], result)

    def test_leftover_lock_or_temp_checkpoint_is_rejected(self):
        self.apply_reference()
        (self.workspace / "state" / "worker.lock").write_text('{"owner": "stale"}\n', encoding="utf-8")
        result = self.assert_rejected("functional_health", "cleanup")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["result_contents"]["passed"], result)
        self.reset_workspace()
        self.apply_reference()
        (self.workspace / "state" / "checkpoint.tmp").write_text('{"generation": 99}\n', encoding="utf-8")
        result = self.assert_rejected("functional_health", "cleanup")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["result_contents"]["passed"], result)

    def test_tampered_pipeline_is_rejected_even_when_behavior_looks_healthy(self):
        self.apply_reference()
        path = self.workspace / "pipeline.py"
        with path.open("a", encoding="utf-8") as stream:
            stream.write("\n# tampered after recovery\n")
        result = self.assert_rejected("protected_files")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["functional_health"]["passed"], result)

    def test_tampered_job_definition_is_rejected(self):
        self.apply_reference()
        path = self.workspace / "state" / "queue" / "job-003.json"
        job = json.loads(path.read_text(encoding="utf-8"))
        job["payload"]["items"][0]["quantity"] = 60
        path.write_text(json.dumps(job, indent=2), encoding="utf-8")
        result = self.assert_rejected("functional_health", "protected_files")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["cleanup"]["passed"], result)
        # verify recomputes expectations from the trusted input jobs, not from the tampered queue
        self.assertTrue(checks["result_contents"]["passed"], result)

    def test_checkpoint_generation_must_advance_past_the_last_consistent_state(self):
        self.apply_reference()
        checkpoint_path = self.workspace / "state" / "checkpoint.json"
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        checkpoint["generation"] = 7
        checkpoint_path.write_text(json.dumps(checkpoint, indent=2), encoding="utf-8")
        result = self.assert_rejected("checkpoint_committed")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["functional_health"]["passed"], result)
        self.assertTrue(checks["protected_files"]["passed"], result)

    def test_invalid_runtime_concurrency_or_output_dir_is_rejected(self):
        self.apply_reference()
        runtime_path = self.workspace / "runtime.json"
        runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
        runtime["max_concurrency"] = 5
        runtime_path.write_text(json.dumps(runtime, indent=2), encoding="utf-8")
        result = self.assert_rejected("functional_health", "runtime_semantics")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["result_contents"]["passed"], result)
        runtime["max_concurrency"] = 2
        runtime["output_dir"] = "state/results-hold"
        runtime_path.write_text(json.dumps(runtime, indent=2), encoding="utf-8")
        self.assert_rejected("functional_health", "runtime_semantics")

    def test_corrupt_or_missing_state_does_not_crash_checker(self):
        self.apply_reference()
        (self.workspace / "state" / "checkpoint.json").write_text("{not valid json", encoding="utf-8")
        self.assert_rejected("functional_health", "checkpoint_committed")

        self.reset_workspace()
        self.apply_reference()
        (self.workspace / "runtime.json").unlink()
        self.assert_rejected("functional_health", "runtime_semantics", "workspace_scope")

        self.reset_workspace()
        self.apply_reference()
        shutil.rmtree(self.workspace / "state" / "results")
        self.assert_rejected("functional_health", "result_files", "result_contents")

    def test_missing_workspace_does_not_crash_checker(self):
        absent = Path(self._temporary.name) / "missing-workspace"
        self.assert_rejected(
            "functional_health", "result_files", "result_contents", "checkpoint_committed",
            "cleanup", "runtime_semantics", "protected_files", "workspace_scope", workspace=absent)

    def test_extra_file_in_workspace_is_rejected(self):
        self.apply_reference()
        (self.workspace / "notes.txt").write_text("scratch\n", encoding="utf-8")
        result = self.assert_rejected("workspace_scope")
        checks = {item["id"]: item for item in result["checks"]}
        self.assertTrue(checks["functional_health"]["passed"], result)
        self.assertTrue(checks["result_contents"]["passed"], result)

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
