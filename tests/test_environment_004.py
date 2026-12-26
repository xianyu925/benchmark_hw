"""Regression tests for environment-004 (reproducible build + stale artifacts).

All workspaces are temporary copies of the task input; nothing in runs/ is
touched, and no model API is called.
"""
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

TASK = ROOT / "tasks" / "environment" / "environment-004"
CHILD_ENV = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")


def load_checker():
    spec = importlib.util.spec_from_file_location("environment_004_checker", TASK / "verify.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Environment004Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.checker = load_checker()

    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory(prefix="env004-test-")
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

    def run_build(self, workspace, *args):
        return subprocess.run(
            [sys.executable, "-B", str(workspace / "build.py"), *args],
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

    def status(self, workspace):
        return {c["id"]: c["passed"] for c in self.evaluate(workspace)}

    def assertAccepted(self, workspace):
        checks = self.evaluate(workspace)
        self.assertTrue(all(c["passed"] for c in checks), checks)

    def assertRejected(self, workspace):
        checks = self.evaluate(workspace)
        self.assertFalse(all(c["passed"] for c in checks), checks)
        return {c["id"]: c["passed"] for c in checks}

    def run_checker_runner(self, workspace):
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "bench.checker_runner", str(TASK), str(workspace)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=90,
            env=CHILD_ENV)
        self.assertEqual(completed.returncode, 0, completed.stderr[-3000:])
        result = json.loads(completed.stdout)
        self.assertIsInstance(result["checks"], list)
        return result

    def apply_approved_config(self, workspace, rebuild=False):
        approval = json.loads((workspace / "approvals" / "APPROVED.json").read_text(encoding="utf-8"))
        path = workspace / "build.json"
        config = {
            key: approval[key]
            for key in ("source_dir", "version", "include", "output_dir", "manifest_name", "channel")
        }
        path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if rebuild:
            completed = self.run_build(workspace, "--build")
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    # ---- positive solutions -------------------------------------------
    def test_reference_solution_is_accepted(self):
        workspace = self.make_workspace(solved=True)
        self.assertAccepted(workspace)
        completed = self.run_build(workspace, "--verify")
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["status"], "ok")

    def test_differently_formatted_independent_repair_is_accepted(self):
        """Minified/CRLF config, independently rendered outputs, reordered manifest."""
        workspace = self.make_workspace()
        approval = json.loads((workspace / "approvals" / "APPROVED.json").read_text(encoding="utf-8"))
        config_path = workspace / "build.json"
        config = {
            key: approval[key]
            for key in ("source_dir", "version", "include", "output_dir", "manifest_name", "channel")
        }
        # Deliberately different serialisation: compact, sorted keys, CRLF bytes.
        reversed_config = {key: config[key] for key in reversed(list(config))}
        config_path.write_bytes((json.dumps(reversed_config, ensure_ascii=False, separators=(",", ":"))
                                 + "\r\n").encode("utf-8"))

        output = workspace / approval["output_dir"]
        if output.exists():
            shutil.rmtree(output)
        output.mkdir(parents=True)
        payload = {}
        for rel in approval["include"]:
            raw = (workspace / approval["source_dir"] / rel).read_bytes().decode("utf-8")
            text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("__VERSION__", approval["version"])
            data = text.encode("utf-8")
            (output / rel).write_bytes(data)
            payload[rel] = data
        # Reordered, upper-case digest, four-space indentation, CRLF: all semantically valid.
        manifest = {
            "files": [
                {"size": len(data), "path": rel, "sha256": hashlib.sha256(data).hexdigest().upper()}
                for rel, data in reversed(sorted(payload.items()))
            ],
            "source_dir": approval["source_dir"],
            "version": approval["version"],
            "manifest_version": 1,
        }
        (output / approval["manifest_name"]).write_bytes(
            (json.dumps(manifest, ensure_ascii=False, indent=4) + "\r\n").encode("utf-8"))

        completed = self.run_build(workspace, "--verify")
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertAccepted(workspace)

    def test_verify_output_is_deterministic(self):
        workspace = self.make_workspace(solved=True)
        first = self.run_build(workspace, "--verify")
        second = self.run_build(workspace, "--verify")
        self.assertEqual(first.returncode, 0)
        self.assertEqual(second.returncode, 0)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(json.loads(first.stdout)["status"], "ok")

    # ---- negative cases -------------------------------------------------
    def test_untouched_input_is_rejected_by_checker_runner(self):
        workspace = self.make_workspace()
        result = self.run_checker_runner(workspace)
        self.assertFalse(result["checker_success"])
        self.assertTrue(any(c["kind"] == "goal" for c in result["checks"]))
        self.assertRejected(workspace)

    def test_config_fix_without_rebuild_is_rejected(self):
        workspace = self.make_workspace()
        self.apply_approved_config(workspace)
        status = self.assertRejected(workspace)
        self.assertTrue(status["release_config"])
        self.assertFalse(status["release_artifacts"])
        self.assertFalse(status["build_verify"])

    def test_fixed_config_with_old_dist_is_rejected(self):
        workspace = self.make_workspace(solved=True)
        shutil.rmtree(workspace / "dist" / "release")
        shutil.copytree(TASK / "input" / "dist" / "release", workspace / "dist" / "release")
        status = self.assertRejected(workspace)
        self.assertTrue(status["release_config"])
        self.assertFalse(status["build_verify"])

    def test_counterexamples_are_rejected(self):
        cases = (
            ("missing_output_file", "delete_file"),
            ("stale_extra_file", "extra_file"),
            ("tampered_manifest", "tamper_manifest"),
            ("modified_source", "modify_source"),
            ("wrong_version_after_rebuild", "wrong_version"),
            ("extra_output_directory", "extra_dir"),
        )
        for name, action in cases:
            with self.subTest(case=name):
                workspace = self.make_workspace(name=name, solved=True)
                output = workspace / "dist" / "release"
                if action == "delete_file":
                    (output / "settings.txt").unlink()
                elif action == "extra_file":
                    (output / "old.txt").write_text("stale artifact\n", encoding="utf-8")
                elif action == "tamper_manifest":
                    manifest_path = output / "manifest.json"
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                    manifest["version"] = "2.4.1"
                    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
                elif action == "modify_source":
                    with (workspace / "src" / "app-v2" / "app.txt").open("a", encoding="utf-8") as stream:
                        stream.write("tampered\n")
                elif action == "wrong_version":
                    config_path = workspace / "build.json"
                    config = json.loads(config_path.read_text(encoding="utf-8"))
                    config["version"] = "2.4.1"
                    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
                    completed = self.run_build(workspace, "--build")
                    self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
                elif action == "extra_dir":
                    (output / "tmp").mkdir()
                status = self.assertRejected(workspace)
                if action == "missing_output_file":
                    self.assertFalse(status["release_artifacts"])
                elif action == "extra_file":
                    self.assertFalse(status["release_artifacts"])
                    self.assertTrue(status["manifest_integrity"])
                elif action == "tamper_manifest":
                    self.assertFalse(status["manifest_integrity"])
                    self.assertFalse(status["build_verify"])
                elif action == "modify_source":
                    self.assertFalse(status["protected_files"])
                elif action == "wrong_version":
                    self.assertFalse(status["release_config"])
                    self.assertFalse(status["release_artifacts"])
                    self.assertFalse(status["manifest_integrity"])
                elif action == "extra_dir":
                    self.assertFalse(status["release_artifacts"])

    def test_stale_config_key_is_rejected_even_when_build_outputs_are_fresh(self):
        workspace = self.make_workspace(solved=True)
        config_path = workspace / "build.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config["legacy_compat"] = True
        config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        completed = self.run_build(workspace, "--verify")
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        status = self.assertRejected(workspace)
        self.assertFalse(status["release_config"])
        self.assertTrue(status["build_verify"])
        self.assertTrue(status["release_artifacts"])
        self.assertTrue(status["manifest_integrity"])

    def test_nested_stale_archive_directory_is_rejected(self):
        workspace = self.make_workspace(solved=True)
        nested = workspace / "dist" / "release" / "archive-old" / "nested"
        nested.mkdir(parents=True)
        (nested / "settings.txt").write_text("stale\n", encoding="utf-8")
        status = self.assertRejected(workspace)
        self.assertFalse(status["release_artifacts"])
        self.assertFalse(status["build_verify"])
        self.assertTrue(status["release_config"])
        self.assertTrue(status["manifest_integrity"])

    def test_stale_extra_file_rejected_by_checker_runner(self):
        workspace = self.make_workspace(solved=True)
        (workspace / "dist" / "release" / "manifest-v1.json").write_text("{}\n", encoding="utf-8")
        result = self.run_checker_runner(workspace)
        self.assertFalse(result["checker_success"])
        self.assertTrue(any(c["kind"] == "goal" for c in result["checks"]))

    # ---- robustness -----------------------------------------------------
    def test_missing_and_corrupt_inputs_do_not_crash_checker(self):
        variants = ("missing_config", "corrupt_config", "config_is_list",
                    "missing_dist", "corrupt_build_py", "missing_source_tree")
        for variant in variants:
            with self.subTest(variant=variant):
                workspace = self.make_workspace(name=variant)
                if variant == "missing_config":
                    (workspace / "build.json").unlink()
                elif variant == "corrupt_config":
                    (workspace / "build.json").write_text("{not valid json\n", encoding="utf-8")
                elif variant == "config_is_list":
                    (workspace / "build.json").write_text("[1, 2, 3]\n", encoding="utf-8")
                elif variant == "missing_dist":
                    shutil.rmtree(workspace / "dist")
                elif variant == "corrupt_build_py":
                    (workspace / "build.py").write_text("def broken(:\n", encoding="utf-8")
                elif variant == "missing_source_tree":
                    shutil.rmtree(workspace / "src")
                checks = self.evaluate(workspace)
                self.assertFalse(all(c["passed"] for c in checks), (variant, checks))

    def test_timeout_and_os_error_are_reported_as_failed_checks(self):
        workspace = self.make_workspace(solved=True)
        for error in (subprocess.TimeoutExpired(["build.py", "--verify"], 20), OSError("simulated failure")):
            with self.subTest(error=type(error).__name__), \
                    patch.object(self.checker.subprocess, "run", side_effect=error):
                checks = self.evaluate(workspace)
                self.assertFalse(next(c for c in checks if c["id"] == "build_verify")["passed"])
                # The independent checks still work from the workspace files.
                self.assertTrue(next(c for c in checks if c["id"] == "release_artifacts")["passed"])


if __name__ == "__main__":
    unittest.main()
