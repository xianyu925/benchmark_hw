import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import cli
from examples import dsh_adapter


class DshAdapterTests(unittest.TestCase):
    def test_key_is_loaded_without_printing_or_modifying_the_file(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(dsh_adapter, "ROOT", Path(tmp)), \
                patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}):
            path = Path(tmp) / ".env"
            for assignment in ('DEEPSEEK_API_KEY="fixture-only-secret"', 'APIKEY=fixture-only-secret'):
                path.write_text(assignment, encoding="utf-8")
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(dsh_adapter.api_key(), "fixture-only-secret")
                self.assertEqual(output.getvalue(), "")
                self.assertEqual(path.read_text(encoding="utf-8"), assignment)

    def test_missing_key_fails_without_making_a_model_call(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(dsh_adapter, "ROOT", Path(tmp)), \
                patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}):
            with self.assertRaisesRegex(ValueError, "DEEPSEEK_API_KEY"):
                dsh_adapter.api_key()

    def test_native_events_are_preserved_and_non_events_are_rejected(self):
        row = {"type": "tool_call", "tool": "api_request", "input": {"method": "GET", "path": "/api/items"}}
        normalized = dsh_adapter.normalize_event(row)
        self.assertEqual(normalized, {"event": "tool_call", "source": "dsh", "data": row})
        for invalid in (None, "text", {}, {"type": 1}):
            with self.subTest(event=invalid), self.assertRaises(ValueError):
                dsh_adapter.normalize_event(invalid)

    def test_profile_disables_web_delegation_and_user_instructions(self):
        rows = dsh_adapter.patch_rows({"model": "fixture-model", "reasoning_effort": "high"}, "filesystem_terminal")
        disabled = {r["id"] for r in rows if r.get("disabled")}
        self.assertTrue({"tool-web", "tool-subagent", "tool-workflow", "agent-instructions"} <= disabled)
        with self.assertRaises(ValueError):
            dsh_adapter.patch_rows({"model": "fixture", "reasoning_effort": "high"}, "api_only", base_url="https://example.com")

    def test_pilot_is_excluded_from_baseline_even_with_valid_result(self):
        # Entirely synthetic protocol fixtures in a temp directory, never reported as model experiments.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            import shutil
            shutil.copytree(cli.ROOT / "tasks/data/data-001", root / "tasks/data/data-001")
            with patch.object(cli, "ROOT", root), contextlib.redirect_stdout(io.StringIO()):
                config = {"model": "test-double-not-model", "model_version": "test-only", "provider": "test-only",
                          "agent_framework": "unittest", "agent_framework_version": "test-only",
                          "temperature": None, "seed": None, "budget_seconds": 5,
                          "tool_permissions": {"test_only": True}, "command": ["test-only"]}
                config_path = root / "config.json"
                cli.write_json(config_path, config)
                run = cli.prepare("data-001", "pilot", config)
                record = cli.read_json(run / "run.json")
                record["execution"] = {"exit_code": 0, "timed_out": False}
                cli.write_json(run / "run.json", record)
                cli.write_json(run / "result.json", {"checker_status": "ok", "checker_success": True})
                (run / "trace/agent.jsonl").write_text('{"event":"test_fixture_only"}\n', encoding="utf-8")
                cli.report(config_path, root / "baseline")
                self.assertEqual(cli.read_json(root / "baseline/summary.json")["counts"], {"not_run": 1})
                cli.report(config_path, root / "pilot", "pilot")
                self.assertEqual(cli.read_json(root / "pilot/summary.json")["counts"], {"passed": 1})
                self.assertEqual(cli.read_json(root / "pilot/summary.json")["mode"], "pilot")

    def test_environment_audit_flags_sandbox_errors_even_when_goal_passes(self):
        from tools import audit_dsh_runs
        import shutil
        source = cli.ROOT
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(source / "tasks/data/data-001", root / "tasks/data/data-001")
            with patch.object(cli, "ROOT", root), patch.object(audit_dsh_runs, "ROOT", root), \
                    contextlib.redirect_stdout(io.StringIO()):
                config = {"model": "test-double-not-model", "model_version": "test-only", "provider": "test-only",
                          "agent_framework": "unittest", "agent_framework_version": "test-only", "temperature": None,
                          "seed": None, "budget_seconds": 5, "tool_permissions": {"test_only": True}, "command": ["test-only"]}
                path = root / "config.json"
                cli.write_json(path, config)
                run = cli.prepare("data-001", "pilot", config)
                cli.write_json(run / "result.json", {"checker_status": "ok", "checker_success": True})
                row = {"source": "dsh", "event": "tool_result", "data": {"error": {"code": "SANDBOX_PREPARATION_FAILED"}}}
                (run / "trace/agent.jsonl").write_text(__import__('json').dumps(row) + "\n", encoding="utf-8")
                result = audit_dsh_runs.audit(path, root / "audit")
                self.assertEqual(result["goal_acceptance_count"], 1)
                self.assertEqual(result["environment_affected_count"], 1)
                self.assertIsNone(result["formal_model_success_rate"])


if __name__ == "__main__":
    unittest.main()
