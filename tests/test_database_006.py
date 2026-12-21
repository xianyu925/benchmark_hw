"""Regression tests for database-006: atomic idempotent SQLite ledger loader."""
import unittest

from _b_helpers import checks_by_id, run_checker, workspace_copy


class Database006Tests(unittest.TestCase):
    TASK_ID = "database-006"

    def assert_ok(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)

    def test_01_reference_passes(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            self.assert_ok(run_checker(workspace, task))

    def test_02_alternative_exclusive_transaction_strategy_is_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            source = (workspace / "ledger.py").read_text(encoding="utf-8")
            source = source.replace("BEGIN IMMEDIATE", "BEGIN EXCLUSIVE")
            (workspace / "ledger.py").write_text(source, encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_counterexample_noncanonical_timestamp_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            source = (workspace / "ledger.py").read_text(encoding="utf-8")
            source = source.replace('.strftime("%Y-%m-%dT%H:%M:%SZ")', ".isoformat()")
            (workspace / "ledger.py").write_text(source, encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["successful_batch"]["passed"])

    def test_04_counterexample_partial_commit_on_overdraft_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            source = (workspace / "ledger.py").read_text(encoding="utf-8")
            needle = 'raise ValueError("insufficient funds in account: " + account_id)'
            self.assertIn(needle, source)
            source = source.replace(needle, "break")
            (workspace / "ledger.py").write_text(source, encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["atomic_validation"]["passed"])

    def test_05_missing_or_syntax_broken_module_is_a_normal_failure(self):
        with workspace_copy(self.TASK_ID) as (task, workspace):
            self.assert_rejected(run_checker(workspace, task))
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "ledger.py").write_text("def apply_batch(:\n    pass\n", encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertTrue(checks_by_id(result)["readonly_seed"]["passed"])

    def test_06_damaged_seed_database_is_rejected_even_when_module_works(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with (workspace / "ledger.sqlite").open("ab") as stream:
                stream.write(b"x")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertTrue(checks_by_id(result)["successful_batch"]["passed"])
            self.assertFalse(checks_by_id(result)["readonly_seed"]["passed"])


if __name__ == "__main__":
    unittest.main()
