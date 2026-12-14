"""Authoring regression checks; these records are test fixtures, never baselines."""
import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import cli

SOURCE = cli.ROOT


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="verifyflow-workflow-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        for name in ("templates", "docs"):
            shutil.copytree(SOURCE / name, self.root / name)
        shutil.copytree(SOURCE / "tasks/data/data-001", self.root / "tasks/data/data-001")
        self.root_patch = patch.object(cli, "ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)

    def quietly(self, function, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            return function(*args)

    def test_progress_tracks_uncreated_tasks_and_new_drafts(self):
        rows = self.quietly(cli.progress)
        self.assertEqual(len(rows), 50)
        self.assertEqual(sum(r["status"] == "planned" for r in rows), 49)
        self.quietly(cli.new_task, "data", "data-002")
        rows = self.quietly(cli.progress, "B")
        self.assertEqual(len(rows), 13)
        self.assertEqual(next(r for r in rows if r["task_id"] == "data-002")["status"], "draft")
        self.assertTrue(self.quietly(cli.validate))
        with self.assertRaisesRegex(ValueError, "No tasks"):
            self.quietly(cli.progress, "unknown")

    def test_plan_reassignment_is_used_by_new_task(self):
        path = self.root / "docs/task_plan.csv"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("data-002,data,B", "data-002,data,NewOwner"), encoding="utf-8")
        self.quietly(cli.new_task, "data", "data-002")
        meta = cli.read_json(cli.find_task("data-002") / "task.json")
        self.assertEqual(meta["owner"], "NewOwner")
        self.assertNotIn("reviewer", meta)
        self.assertTrue(self.quietly(cli.validate))
        meta["owner"] = "mismatch"
        cli.write_json(cli.find_task("data-002") / "task.json", meta)
        self.assertFalse(self.quietly(cli.validate))
        with self.assertRaisesRegex(ValueError, "not in task_plan"):
            self.quietly(cli.new_task, "data", "data-099")

    def test_duplicate_plan_is_rejected(self):
        path = self.root / "docs/task_plan.csv"
        with path.open("a", encoding="utf-8") as stream:
            stream.write("data-001,data,B,demo\n")
        self.assertFalse(self.quietly(cli.validate))


    def test_submission_needs_ready_tasks_but_no_cross_review(self):
        # Static-gate fixtures only: not model experiments or claims of solved tasks.
        for task_id, planned in cli.task_plan().items():
            task = self.root / "tasks" / planned["category"] / task_id
            if not task.exists():
                self.quietly(cli.new_task, planned["category"], task_id)
            meta = cli.read_json(task / "task.json")
            meta.update(title="Temporary structural fixture", status="ready")
            cli.write_json(task / "task.json", meta)
            (task / "PROMPT.md").write_text("Temporary structural fixture", encoding="utf-8")
            (task / "reference/solve.py").write_text("# Static fixture, not executed here\n", encoding="utf-8")
            (task / "verify.py").write_text("def evaluate(workspace, task_dir):\n    return []\n", encoding="utf-8")
        self.assertTrue(self.quietly(cli.validate, True))
        self.assertFalse((self.root / "reviews").exists())
        path = cli.find_task("data-001") / "task.json"
        meta = cli.read_json(path)
        meta["status"] = "draft"
        cli.write_json(path, meta)
        self.assertFalse(self.quietly(cli.validate, True))

    def test_metadata_rejects_invalid_capabilities_and_unfinished_title(self):
        task = cli.find_task("data-001")
        original = cli.read_json(task / "task.json")
        for value in ([None], [""], ["duplicate", "duplicate"]):
            with self.subTest(capabilities=value):
                cli.write_json(task / "task.json", {**original, "capabilities": value})
                self.assertFalse(self.quietly(cli.validate))
        cli.write_json(task / "task.json", {**original, "title": "TODO", "status": "ready"})
        self.assertFalse(self.quietly(cli.validate))


if __name__ == "__main__":
    unittest.main()
