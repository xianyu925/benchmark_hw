"""Integration tests use isolated copies; test doubles never become model results."""
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import cli

SOURCE = cli.ROOT
DEMO_IDS = [f"{category}-001" for category in cli.CATEGORIES]


class DemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="verifyflow-tests-")
        cls.root = Path(cls.temporary.name)
        for name in ("bench", "tasks", "templates"):
            shutil.copytree(SOURCE / name, cls.root / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        cls.root_patch = patch.object(cli, "ROOT", cls.root)
        cls.root_patch.start()

    @classmethod
    def tearDownClass(cls):
        cls.root_patch.stop()
        cls.temporary.cleanup()

    def quietly(self, function, *args, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return function(*args, **kwargs)

    def reference(self, task_id):
        passed, run = self.quietly(cli.execute_run, task_id, "reference")
        self.assertTrue(passed, (task_id, cli.read_json(run / "result.json")))
        return run

    def test_01_metadata_and_all_reference_solutions(self):
        self.assertTrue(self.quietly(cli.validate))
        for task_id in DEMO_IDS:
            with self.subTest(task=task_id):
                run = self.reference(task_id)
                self.assertEqual(cli.read_json(run / "run.json")["mode"], "reference")
                self.assertEqual(cli.check_trace(run), "missing")

    def test_02_untouched_inputs_are_rejected_without_checker_crashes(self):
        for task_id in DEMO_IDS:
            with self.subTest(task=task_id):
                run = cli.prepare(task_id)
                result = cli.evaluate(run)
                self.assertEqual(result["checker_status"], "ok", result)
                self.assertFalse(result["checker_success"])

    def test_03_alternative_valid_schedule_is_accepted(self):
        run = self.reference("planning-001")
        path = run / "workspace" / "schedule.json"
        rows = cli.read_json(path)
        next(r for r in rows if r["task_id"] == "prep")["start"] = 1
        rows.reverse()
        cli.write_json(path, rows)
        self.assertTrue(cli.evaluate(run)["checker_success"])

    def test_04_goal_output_does_not_hide_readonly_input_damage(self):
        run = self.reference("data-001")
        with (run / "workspace" / "orders.csv").open("a", encoding="utf-8") as stream:
            stream.write("damaged\n")
        result = cli.evaluate(run)
        self.assertFalse(result["checker_success"])
        self.assertTrue(next(c for c in result["checks"] if c["id"] == "ledger")["passed"])

    def test_05_resource_conflict_rejected(self):
        run = self.reference("planning-001")
        path = run / "workspace" / "schedule.json"
        rows = cli.read_json(path)
        next(r for r in rows if r["task_id"] == "assay-b")["start"] = 3
        cli.write_json(path, rows)
        result = cli.evaluate(run)
        self.assertFalse(result["checker_success"])
        self.assertFalse(next(c for c in result["checks"] if c["id"] == "resources")["passed"])

    def test_06_browser_protected_records_rejected(self):
        run = self.reference("browser-001")
        path = run / "workspace" / "state.json"
        state = cli.read_json(path)
        next(t for t in state["tickets"] if t["id"] == 102)["owner"] = "Lin"
        cli.write_json(path, state)
        result = cli.evaluate(run)
        self.assertFalse(result["checker_success"])
        self.assertTrue(next(c for c in result["checks"] if c["id"] == "targets")["passed"])

    def test_07_malformed_outputs_are_task_failures(self):
        examples = [("data-001", "ledger.json", [None]),
                    ("documents-001", "decisions.json", [{"request_id": []}]),
                    ("planning-001", "schedule.json", [{"task_id": "prep", "start": True, "room": "R1"}]),
                    ("browser-001", "state.json", {"tickets": [None]}),
                    ("api-001", "state.json", {"reservations": {}})]
        for task_id, filename, data in examples:
            with self.subTest(task=task_id):
                run = cli.prepare(task_id)
                cli.write_json(run / "workspace" / filename, data)
                result = cli.evaluate(run)
                self.assertEqual(result["checker_status"], "ok", result)
                self.assertFalse(result["checker_success"])

    def test_08_new_task_template_cannot_pass_or_overwrite(self):
        with tempfile.TemporaryDirectory(prefix="verifyflow-authoring-") as tmp:
            root = Path(tmp)
            shutil.copytree(SOURCE / "templates", root / "templates")
            with patch.object(cli, "ROOT", root):
                self.quietly(cli.new_task, "data", "data-002")
                self.assertTrue(self.quietly(cli.validate))
                with self.assertRaises(ValueError):
                    cli.new_task("data", "data-002")
                path = root / "tasks/data/data-002/task.json"
                meta = cli.read_json(path)
                meta["status"] = "ready"
                cli.write_json(path, meta)
                self.assertFalse(self.quietly(cli.validate))
                with self.assertRaises(ValueError):
                    cli.new_task("data", "code-099")

    def test_09_task_changes_invalidate_old_runs(self):
        run = cli.prepare("data-001")
        path = cli.find_task("data-001") / "input/suppliers.json"
        original = path.read_bytes()
        try:
            path.write_bytes(original + b"\n")
            with self.assertRaisesRegex(ValueError, "Task changed"):
                cli.evaluate(run)
        finally:
            path.write_bytes(original)

    def test_10_reference_runs_are_excluded_from_baseline_report(self):
        config = {"model": "test-double-not-a-model", "model_version": "test-only",
                  "provider": "test-only", "agent_framework": "unittest",
                  "agent_framework_version": "test-only", "temperature": 0, "seed": 0,
                  "tool_permissions": {"test": True}, "budget_seconds": 5,
                  "command": [sys.executable, "-c", "pass"]}
        path = self.root / "test-config.json"
        cli.write_json(path, config)
        output = self.root / "test-report"
        self.quietly(cli.report, path, output)
        summary = cli.read_json(output / "summary.json")
        self.assertEqual(summary["counts"], {"not_run": len(cli.task_dirs())})
        self.assertIsNone(summary["success_rate"])

    def test_11_placeholder_baseline_is_rejected(self):
        with self.assertRaises(ValueError):
            cli.load_config(SOURCE / "experiments/baseline.example.json")

    def test_12_submission_preflight_rejects_demo(self):
        self.assertFalse(self.quietly(cli.validate, True))

    def test_13_trace_format_is_checked(self):
        run = cli.prepare("data-001")
        trace = run / "trace/agent.jsonl"
        trace.write_text("not json\n", encoding="utf-8")
        self.assertEqual(cli.check_trace(run), "invalid")
        trace.write_text('{"event":"test_only"}\n', encoding="utf-8")
        self.assertEqual(cli.check_trace(run), "present")

    def test_14_checker_contract_rejects_empty_check_list(self):
        with tempfile.TemporaryDirectory(prefix="verifyflow-checker-") as tmp:
            path = Path(tmp)
            (path / "verify.py").write_text("def evaluate(workspace, task_dir):\n    return []\n", encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", "-m", "bench.checker_runner", str(path), str(path)],
                                    cwd=self.root, capture_output=True)
            self.assertNotEqual(result.returncode, 0)

    def test_15_external_command_trace_and_report(self):
        # A protocol test double, not an LLM. All records remain in the temp copy.
        program = "import json,os; from pathlib import Path; text=Path('suppliers.json').read_text(encoding='utf-8'); Path(os.environ['BENCH_TRACE']).write_text(json.dumps({'event':'test_fixture_read','bytes':len(text)})+'\\n',encoding='utf-8')"
        config = {"model": "test-double-not-a-model", "model_version": "test-only",
                  "provider": "test-only", "agent_framework": "unittest",
                  "agent_framework_version": "test-only", "temperature": 0, "seed": 0,
                  "tool_permissions": {"test": True}, "budget_seconds": 5,
                  "command": ["{python}", "-c", program]}
        success, run = self.quietly(cli.execute_run, "data-001", "baseline", config)
        self.assertFalse(success)  # The fixture reads an input but does not solve the task.
        self.assertEqual(cli.check_trace(run), "present")
        self.assertEqual(cli.read_json(run / "run.json")["execution"]["exit_code"], 0)
        path = self.root / "adapter-test-config.json"
        cli.write_json(path, config)
        output = self.root / "adapter-test-report"
        self.quietly(cli.report, path, output)
        self.assertEqual(cli.read_json(output / "summary.json")["counts"], {"failed": 1, "not_run": len(cli.task_dirs()) - 1})
        (run / "trace/agent.jsonl").unlink()
        self.quietly(cli.report, path, output)
        self.assertEqual(cli.read_json(output / "summary.json")["counts"], {"incomplete_trace": 1, "not_run": len(cli.task_dirs()) - 1})

    def test_16_api_correct_state_without_required_recovery_is_rejected(self):
        run = self.reference("api-001")
        path = run / "workspace/events.jsonl"
        events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        first_query = next(i for i, e in enumerate(events) if e["method"] == "GET" and e["path"] == "/api/reservations")
        del events[first_query]
        path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        result = cli.evaluate(run)
        self.assertFalse(result["checker_success"])
        self.assertTrue(next(c for c in result["checks"] if c["id"] == "reservation")["passed"])

    def test_17_correct_database_with_unreplayable_script_is_rejected(self):
        run = self.reference("database-001")
        (run / "workspace/migration.sql").write_text("SELECT 1;", encoding="utf-8")
        result = cli.evaluate(run)
        self.assertFalse(result["checker_success"])
        self.assertTrue(next(c for c in result["checks"] if c["id"] == "schema")["passed"])
        self.assertTrue(next(c for c in result["checks"] if c["id"] == "migrated_data")["passed"])
        self.assertFalse(next(c for c in result["checks"] if c["id"] == "migration_replay")["passed"])

    def test_18_per_task_service_extension(self):
        path = cli.find_task("api-001") / "service.py"
        path.write_text("import sys,runpy\nfrom pathlib import Path\nsys.path.insert(0,str(Path(__file__).resolve().parents[3]))\nsys.argv += ['--mode','api']\nrunpy.run_module('bench.server',run_name='__main__')\n", encoding="utf-8")
        try:
            self.reference("api-001")
        finally:
            path.unlink()

    def test_19_nonterminating_submission_is_not_a_checker_error(self):
        import importlib.util
        path = cli.find_task("code-001") / "verify.py"
        spec = importlib.util.spec_from_file_location("timeout_checker", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with patch.object(module.subprocess, "run", side_effect=subprocess.TimeoutExpired("fixture", 5)):
            checks = module.evaluate(self.root, path.parent)
        self.assertTrue(checks)
        self.assertFalse(checks[0]["passed"])
        self.assertEqual(checks[0]["kind"], "goal")


if __name__ == "__main__":
    unittest.main()
