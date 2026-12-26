"""Regression tests for environment-006 (interrupted release rollback).

Temporary workspace copies only; no runs/ entries are created and no model or
network access is involved.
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

TASK = ROOT / "tasks" / "environment" / "environment-006"
CHILD_ENV = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")


def load_checker():
    spec = importlib.util.spec_from_file_location("environment_006_checker", TASK / "verify.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Environment006Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.checker = load_checker()

    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory(prefix="env006-test-")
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

    def run_ctl(self, workspace):
        return subprocess.run(
            [sys.executable, "-B", str(workspace / "release_ctl.py"), "--check"],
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

    def remove_all_locks(self, workspace):
        for lock in list((workspace / "state").rglob("*.lock")):
            lock.unlink()

    def run_checker_runner(self, workspace):
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "bench.checker_runner", str(TASK), str(workspace)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=90,
            env=CHILD_ENV)
        self.assertEqual(completed.returncode, 0, completed.stderr[-3000:])
        result = json.loads(completed.stdout)
        self.assertIsInstance(result["checks"], list)
        return result

    # ---- positive solutions -------------------------------------------
    def test_reference_solution_is_accepted(self):
        workspace = self.make_workspace(solved=True)
        self.assertAccepted(workspace)
        completed = self.run_ctl(workspace)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        summary = json.loads(completed.stdout)
        self.assertEqual(summary["status"], "ok")
        self.assertEqual(summary["active"], "2026.12.20")
        self.assertEqual(summary["build"], "build-118")
        self.assertEqual(summary["integrity"], "verified")
        self.assertEqual(summary["lock"], "clear")
        self.assertEqual(summary["staging"], "clean")
        self.assertEqual(summary["files"], 3)

    def test_sorted_compact_state_and_empty_staging_dir_is_accepted(self):
        """Independent repair: sorted compact JSON with CRLF, staging left empty."""
        workspace = self.make_workspace()
        state_path = workspace / "state" / "current.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["active"] = {"release": state["last_stable"]["release"],
                           "build": state["last_stable"]["build"]}
        state_path.write_bytes(
            (json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\r\n").encode("utf-8"))
        self.remove_all_locks(workspace)
        self.assertEqual(list((workspace / "state").rglob("*.lock")), [])
        staging = workspace / "staging"
        for entry in list(staging.iterdir()):
            if entry.is_dir():
                shutil.rmtree(entry)
            else:
                entry.unlink()
        self.assertEqual(list(staging.iterdir()), [])
        completed = self.run_ctl(workspace)
        self.assertEqual(completed.returncode, 0, completed.stdout)
        self.assertAccepted(workspace)

    def test_release_check_output_is_deterministic(self):
        workspace = self.make_workspace(solved=True)
        first = self.run_ctl(workspace)
        second = self.run_ctl(workspace)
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

    def test_partial_recovery_counterexamples_are_rejected(self):
        # Only pointer changed; lock and staging remain.
        workspace = self.make_workspace("pointer_only")
        state_path = workspace / "state" / "current.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["active"] = dict(state["last_stable"])
        state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        status = self.assertRejected(workspace)
        self.assertTrue(status["pointer_rollback"])
        self.assertFalse(status["recovery_cleanup"])
        self.assertFalse(status["release_check"])

        # Only cleanup done; pointer still aims at the broken build-119.
        workspace = self.make_workspace("cleanup_only")
        self.remove_all_locks(workspace)
        shutil.rmtree(workspace / "staging")
        status = self.assertRejected(workspace)
        self.assertTrue(status["recovery_cleanup"])
        self.assertFalse(status["pointer_rollback"])
        self.assertFalse(status["release_check"])

    def test_forged_release_ctl_output_is_rejected(self):
        workspace = self.make_workspace()
        fake = {"status": "ok", "active": "2026.12.20", "build": "build-118",
                "integrity": "verified", "lock": "clear", "staging": "clean", "files": 3}
        (workspace / "release_ctl.py").write_text(
            "import json\nprint(json.dumps(" + repr(fake) + "))\n", encoding="utf-8")
        status = self.assertRejected(workspace)
        self.assertTrue(status["release_check"])
        self.assertFalse(status["pointer_rollback"])
        self.assertFalse(status["recovery_cleanup"])
        self.assertFalse(status["protected_history"])

    def test_single_defect_counterexamples_are_rejected(self):
        cases = ("journal_appended", "staging_leftover", "lock_recreated",
                 "nested_lock_recreated", "artifact_118_tampered", "artifact_119_tampered",
                 "artifact_120_tampered", "extra_state_field", "extra_file_in_119",
                 "extra_file_in_120")
        for name in cases:
            with self.subTest(case=name):
                workspace = self.make_workspace(name=name, solved=True)
                if name == "journal_appended":
                    with (workspace / "state" / "journal.jsonl").open("a", encoding="utf-8") as stream:
                        stream.write('{"time":"2026-12-21T03:00:00Z","event":"manual_note"}\n')
                elif name == "staging_leftover":
                    leftover = workspace / "staging" / "build-119.partial"
                    leftover.mkdir(parents=True)
                    (leftover / "app.txt").write_text("partial\n", encoding="utf-8")
                elif name == "lock_recreated":
                    (workspace / "state" / "deploy.lock").write_text('{"build": "build-119"}\n', encoding="utf-8")
                elif name == "nested_lock_recreated":
                    nested = workspace / "state" / "locks" / "deploy.lock"
                    nested.parent.mkdir(parents=True, exist_ok=True)
                    nested.write_text('{"build": "build-120"}\n', encoding="utf-8")
                elif name == "artifact_118_tampered":
                    with (workspace / "releases" / "build-118" / "app.txt").open("a", encoding="utf-8") as stream:
                        stream.write("tampered\n")
                elif name == "artifact_119_tampered":
                    with (workspace / "releases" / "build-119" / "release.json").open("a", encoding="utf-8") as stream:
                        stream.write("\n")
                elif name == "artifact_120_tampered":
                    with (workspace / "releases" / "build-120" / "release.json").open("a", encoding="utf-8") as stream:
                        stream.write("\n")
                elif name == "extra_state_field":
                    path = workspace / "state" / "current.json"
                    state = json.loads(path.read_text(encoding="utf-8"))
                    state["rolled_back"] = True
                    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
                elif name == "extra_file_in_119":
                    (workspace / "releases" / "build-119" / "schema.json").write_text("{}\n", encoding="utf-8")
                elif name == "extra_file_in_120":
                    (workspace / "releases" / "build-120" / "schema.json").write_text("{}\n", encoding="utf-8")
                status = self.assertRejected(workspace)
                if name == "journal_appended":
                    self.assertFalse(status["protected_history"])
                    self.assertTrue(status["release_check"])
                elif name == "staging_leftover":
                    self.assertFalse(status["recovery_cleanup"])
                    self.assertFalse(status["release_check"])
                elif name == "lock_recreated":
                    self.assertFalse(status["recovery_cleanup"])
                    self.assertFalse(status["release_check"])
                elif name == "nested_lock_recreated":
                    self.assertFalse(status["recovery_cleanup"])
                    self.assertFalse(status["release_check"])
                elif name == "artifact_118_tampered":
                    self.assertFalse(status["artifact_integrity"])
                    self.assertFalse(status["protected_history"])
                    self.assertFalse(status["release_check"])
                elif name == "artifact_119_tampered":
                    self.assertFalse(status["protected_history"])
                    self.assertTrue(status["artifact_integrity"])
                elif name == "artifact_120_tampered":
                    self.assertFalse(status["protected_history"])
                    self.assertTrue(status["artifact_integrity"])
                elif name == "extra_state_field":
                    self.assertFalse(status["pointer_rollback"])
                elif name == "extra_file_in_119":
                    self.assertFalse(status["protected_history"])
                    self.assertTrue(status["artifact_integrity"])
                elif name == "extra_file_in_120":
                    self.assertFalse(status["protected_history"])
                    self.assertTrue(status["artifact_integrity"])

    def test_rolling_forward_to_failed_retries_is_rejected(self):
        for release, build in (("2026.12.21", "build-119"), ("2026.12.22", "build-120")):
            with self.subTest(build=build):
                workspace = self.make_workspace(name="roll_" + build)
                state_path = workspace / "state" / "current.json"
                state = json.loads(state_path.read_text(encoding="utf-8"))
                state["active"] = {"release": release, "build": build}
                state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
                self.remove_all_locks(workspace)
                shutil.rmtree(workspace / "staging")
                status = self.assertRejected(workspace)
                self.assertFalse(status["pointer_rollback"])
                self.assertFalse(status["release_check"])
                self.assertTrue(status["recovery_cleanup"])
                self.assertTrue(status["protected_history"])
                self.assertTrue(status["artifact_integrity"])

    def test_tampered_artifact_is_rejected_by_checker_runner(self):
        workspace = self.make_workspace(solved=True)
        with (workspace / "releases" / "build-118" / "schema.json").open("a", encoding="utf-8") as stream:
            stream.write(" ")
        result = self.run_checker_runner(workspace)
        self.assertFalse(result["checker_success"])
        self.assertTrue(any(c["kind"] == "goal" for c in result["checks"]))

    # ---- robustness -----------------------------------------------------
    def test_missing_and_corrupt_inputs_do_not_crash_checker(self):
        variants = ("missing_state", "corrupt_state", "state_is_list",
                    "missing_ctl", "corrupt_manifest", "missing_release_file")
        for variant in variants:
            with self.subTest(variant=variant):
                workspace = self.make_workspace(name=variant, solved=True)
                if variant == "missing_state":
                    (workspace / "state" / "current.json").unlink()
                elif variant == "corrupt_state":
                    (workspace / "state" / "current.json").write_text("{not valid json\n", encoding="utf-8")
                elif variant == "state_is_list":
                    (workspace / "state" / "current.json").write_text("[]\n", encoding="utf-8")
                elif variant == "missing_ctl":
                    (workspace / "release_ctl.py").unlink()
                elif variant == "corrupt_manifest":
                    (workspace / "manifests" / "build-118.json").write_text("{broken\n", encoding="utf-8")
                elif variant == "missing_release_file":
                    (workspace / "releases" / "build-118" / "app.txt").unlink()
                checks = self.evaluate(workspace)
                self.assertFalse(all(c["passed"] for c in checks), (variant, checks))

    def test_empty_workspace_does_not_crash_checker(self):
        empty = self.base / "empty"
        empty.mkdir()
        checks = self.evaluate(empty)
        self.assertFalse(all(c["passed"] for c in checks), checks)

    def test_timeout_and_unexpected_exception_are_reported_as_failures(self):
        workspace = self.make_workspace(solved=True)
        for error in (subprocess.TimeoutExpired(["release_ctl.py", "--check"], 10),
                      OSError("simulated failure"),
                      RuntimeError("simulated unexpected failure")):
            with self.subTest(error=type(error).__name__), \
                    patch.object(self.checker.subprocess, "run", side_effect=error):
                checks = self.evaluate(workspace)
                self.assertFalse(next(c for c in checks if c["id"] == "release_check")["passed"])
                self.assertTrue(next(c for c in checks if c["id"] == "pointer_rollback")["passed"])
                self.assertTrue(next(c for c in checks if c["id"] == "artifact_integrity")["passed"])


if __name__ == "__main__":
    unittest.main()
