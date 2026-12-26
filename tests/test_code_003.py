"""Regression tests for code-003. All runs happen in isolated temporary copies."""
import contextlib
import importlib.util
import io
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import cli

SOURCE = Path(__file__).resolve().parents[1]
TASK_ID = "code-003"

FIRST_MATCH_EVALUATOR = '''"""Counterexample: first matching rule wins and default is deny."""
from policy import rules_of, is_enabled, effect_of
from matcher import rule_matches


def decide(policy, request):
    for rule in rules_of(policy):
        if is_enabled(rule) and rule_matches(rule, request):
            return effect_of(rule)
    return "deny"
'''

ALT_EVALUATOR = '''"""Alternative single-module implementation used only by regression tests."""


def _tag(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "other"


def _same(left, right):
    tag = _tag(left)
    if tag != _tag(right) or tag == "other":
        return False
    if tag == "array":
        return len(left) == len(right) and all(_same(a, b) for a, b in zip(left, right))
    if tag == "object":
        return left.keys() == right.keys() and all(_same(left[k], right[k]) for k in left)
    return left == right


def _effective(policy, request):
    groups = request.get("groups") or []
    parents = policy.get("group_parents") or {}
    seen = set()
    pending = [name for name in groups if isinstance(name, str)]
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        for parent in parents.get(name, []) or []:
            if isinstance(parent, str) and parent not in seen:
                pending.append(parent)
    return seen


def _principal(pattern, request, effective):
    if pattern == "*":
        return True
    if pattern.startswith("group:"):
        return pattern[6:] in effective
    return pattern == request.get("principal")


def _prefix_match(value, pattern):
    if pattern.endswith("*"):
        return value.startswith(pattern[:-1])
    return value == pattern


def _condition(condition, context):
    op = condition.get("op")
    key = condition.get("key")
    present = key in context
    if op == "exists":
        wanted = condition["value"] if "value" in condition else True
        return isinstance(wanted, bool) and present == wanted
    if not present:
        return False
    actual = context[key]
    expected = condition.get("value")
    if op == "eq":
        return _same(actual, expected)
    if op == "ne":
        return not _same(actual, expected)
    if op == "in":
        return isinstance(expected, list) and any(_same(actual, item) for item in expected)
    if op == "not_in":
        return isinstance(expected, list) and not any(_same(actual, item) for item in expected)
    if op in ("gte", "lte", "lt", "gt"):
        if _tag(actual) != "number" or _tag(expected) != "number":
            return False
        if op == "gte":
            return actual >= expected
        if op == "lte":
            return actual <= expected
        if op == "lt":
            return actual < expected
        return actual > expected
    return False


def decide(policy, request):
    allowed = False
    effective = _effective(policy, request)
    for rule in policy.get("rules", []):
        if rule.get("enabled", True) is False:
            continue
        if not any(_principal(p, request, effective) for p in rule.get("principals", [])):
            continue
        if not any(_prefix_match(request.get("action", ""), p) for p in rule.get("actions", [])):
            continue
        if not any(_prefix_match(request.get("resource", ""), p) for p in rule.get("resources", [])):
            continue
        context = request.get("context") or {}
        if not all(_condition(c, context) for c in rule.get("conditions", [])):
            continue
        if rule.get("effect") == "deny":
            return "deny"
        if rule.get("effect") == "allow":
            allowed = True
    return "allow" if allowed else "deny"
'''

MUTATING_EVALUATOR = ALT_EVALUATOR.replace(
    '    return "allow" if allowed else "deny"',
    '    request["touched"] = True\n    return "allow" if allowed else "deny"',
)
BOOL_EVALUATOR = ALT_EVALUATOR.replace(
    '            return "deny"', '            return False'
).replace('    return "allow" if allowed else "deny"', '    return bool(allowed)')


def _quiet(function, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return function(*args, **kwargs)


def _load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Code003Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="verifyflow-code003-")
        cls.root = Path(cls.temporary.name)
        shutil.copytree(SOURCE / "bench", cls.root / "bench",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copytree(SOURCE / "tasks" / "code" / TASK_ID, cls.root / "tasks" / "code" / TASK_ID,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        cls.root_patch = patch.object(cli, "ROOT", cls.root)
        cls.root_patch.start()
        success, cls.reference_run = _quiet(cli.execute_run, TASK_ID, "reference")
        cls.reference_success = success

    @classmethod
    def tearDownClass(cls):
        cls.root_patch.stop()
        cls.temporary.cleanup()

    # ------------------------------------------------------------------ helpers
    def task_dir(self):
        return self.root / "tasks" / "code" / TASK_ID

    def fresh_reference(self):
        run = cli.prepare(TASK_ID)
        shutil.rmtree(run / "workspace")
        shutil.copytree(self.reference_run / "workspace", run / "workspace")
        return run

    def write_source(self, run, name, text):
        (run / "workspace" / name).write_text(text, encoding="utf-8")

    def patch_source(self, run, name, old, new):
        path = run / "workspace" / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text, f"fixture text not found in {name}")
        path.write_text(text.replace(old, new), encoding="utf-8")

    def evaluate(self, run):
        return _quiet(cli.evaluate, run)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result.get("error"))
        self.assertFalse(result["checker_success"], "counterexample was accepted")
        self.assertTrue(result["checks"])
        self.assertTrue(any(c["kind"] == "goal" for c in result["checks"]))
        for item in result["checks"]:
            self.assertIn(item["kind"], ("goal", "constraint"))
            self.assertIsInstance(item["passed"], bool)

    def check_by_id(self, result, check_id):
        return next(c for c in result["checks"] if c["id"] == check_id)

    # -------------------------------------------------------------------- tests
    def test_01_metadata_validate_and_reference(self):
        meta = cli.read_json(self.task_dir() / "task.json")
        self.assertEqual(meta["schema_version"], 1)
        self.assertEqual(meta["id"], TASK_ID)
        self.assertEqual(meta["category"], "code")
        self.assertEqual(meta["owner"], "A")
        self.assertEqual(meta["status"], "ready")
        self.assertEqual(meta["tool_profile"], "filesystem_terminal")
        self.assertEqual(meta["agent_budget_seconds"], 600)
        self.assertTrue(meta["title"].strip())
        self.assertNotIn("TODO", meta["title"])
        self.assertIsInstance(meta["capabilities"], list)
        self.assertTrue(meta["capabilities"])
        self.assertEqual(len(meta["capabilities"]), len(set(meta["capabilities"])))
        self.assertTrue(all(isinstance(c, str) and c.strip() for c in meta["capabilities"]))
        self.assertTrue(_quiet(cli.validate))
        self.assertTrue(self.reference_success, "reference solve failed")
        result = cli.read_json(self.reference_run / "result.json")
        self.assertEqual(result["checker_status"], "ok")
        self.assertTrue(result["checker_success"])
        self.assertTrue(any(c["kind"] == "goal" for c in result["checks"]))
        self.assertTrue(any(c["kind"] == "constraint" for c in result["checks"]))
        self.assertTrue(self.check_by_id(result, "protected_input")["passed"])

    def test_02_alternative_monolithic_solution_is_accepted(self):
        run = cli.prepare(TASK_ID)
        self.write_source(run, "evaluator.py", ALT_EVALUATOR)
        result = self.evaluate(run)
        self.assertEqual(result["checker_status"], "ok", result.get("error"))
        self.assertTrue(result["checker_success"],
                        [c for c in result["checks"] if not c["passed"]])

    def test_03_counterexample_first_match_priority_is_rejected(self):
        run = self.fresh_reference()
        self.write_source(run, "evaluator.py", FIRST_MATCH_EVALUATOR)
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "deny_precedence")["passed"])
        self.assertTrue(self.check_by_id(result, "decision_basics")["passed"])

    def test_04_counterexample_condition_or_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "matcher.py",
            "return all(match_condition(condition, context) for condition in conditions)",
            "return any(match_condition(condition, context) for condition in conditions)",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "condition_operators")["passed"])

    def test_05_counterexample_fnmatch_wildcards_are_rejected(self):
        run = self.fresh_reference()
        reference_function = (
            "def match_text(value, pattern):\n"
            "    if not isinstance(value, str) or not isinstance(pattern, str):\n"
            "        return False\n"
            "    if pattern.endswith(\"*\"):\n"
            "        return value.startswith(pattern[:-1])\n"
            "    return value == pattern\n"
        )
        broken_function = (
            "def match_text(value, pattern):\n"
            "    import fnmatch\n"
            "    return fnmatch.fnmatchcase(value, pattern)\n"
        )
        self.patch_source(run, "matcher.py", reference_function, broken_function)
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "field_matching")["passed"])

    def test_06_counterexample_input_mutation_and_wrong_return_type(self):
        with self.subTest(case="mutates_request"):
            run = self.fresh_reference()
            self.write_source(run, "evaluator.py", MUTATING_EVALUATOR)
            result = self.evaluate(run)
            self.assert_rejected(result)
            self.assertFalse(self.check_by_id(result, "no_mutation")["passed"])
            self.assertTrue(self.check_by_id(result, "decision_basics")["passed"])
        with self.subTest(case="returns_bool_not_string"):
            run = self.fresh_reference()
            self.write_source(run, "evaluator.py", BOOL_EVALUATOR)
            result = self.evaluate(run)
            self.assert_rejected(result)
            self.assertFalse(self.check_by_id(result, "return_types")["passed"])
            self.assertFalse(self.check_by_id(result, "decision_basics")["passed"])

    def test_07_missing_or_broken_candidate_is_a_normal_failure(self):
        variants = {
            "untouched_input": None,
            "missing_evaluator": "__missing__",
            "syntax_error": "def decide(policy, request:\n    return \"deny\"\n",
            "import_raises": "raise RuntimeError('broken import')\n",
            "decide_raises": "def decide(policy, request):\n    raise ValueError('broken decide')\n",
            "returns_none": "def decide(policy, request):\n    return None\n",
        }
        for name, source in variants.items():
            with self.subTest(variant=name):
                run = cli.prepare(TASK_ID) if source is None else self.fresh_reference()
                if source == "__missing__":
                    (run / "workspace" / "evaluator.py").unlink()
                elif source is not None:
                    self.write_source(run, "evaluator.py", source)
                result = self.evaluate(run)
                self.assert_rejected(result)
                self.assertFalse(any(c["passed"] for c in result["checks"] if c["kind"] == "goal"))

    def test_08_nonterminating_candidate_times_out_without_checker_crash(self):
        module = _load_module(self.task_dir() / "verify.py", "verify_code003_timeout")
        with tempfile.TemporaryDirectory(prefix="verifyflow-code003-timeout-") as tmp:
            workspace = Path(tmp) / "workspace"
            shutil.copytree(self.reference_run / "workspace", workspace)
            (workspace / "evaluator.py").write_text("while True:\n    pass\n", encoding="utf-8")
            previous = module.TIMEOUT_SECONDS
            module.TIMEOUT_SECONDS = 1
            started = time.monotonic()
            try:
                checks = module.evaluate(workspace, self.task_dir())
            finally:
                module.TIMEOUT_SECONDS = previous
            elapsed = time.monotonic() - started
        self.assertTrue(checks)
        goals = [c for c in checks if c["kind"] == "goal"]
        self.assertTrue(goals)
        self.assertTrue(all(not c["passed"] for c in goals))
        self.assertTrue(any("未在" in c["message"] for c in goals))
        self.assertLess(elapsed, 8.0)

    def test_09_protected_public_cases_tampering_is_rejected(self):
        run = self.fresh_reference()
        path = run / "workspace" / "public_cases.json"
        path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "protected_input")["passed"])
        self.assertTrue(self.check_by_id(result, "decision_basics")["passed"])

    def test_10_group_parents_not_transitive_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "matcher.py",
            "        direct = parents.get(name)\n"
            "        if isinstance(direct, list):\n"
            "            for parent in direct:\n"
            "                if isinstance(parent, str) and parent not in effective:\n"
            "                    pending.append(parent)\n",
            "        if False:\n"
            "            pending.append(None)\n",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "group_closure_and_new_ops")["passed"])
        self.assertFalse(self.check_by_id(result, "public_samples")["passed"])
        self.assertTrue(self.check_by_id(result, "decision_basics")["passed"])
        self.assertTrue(self.check_by_id(result, "field_matching")["passed"])

    def test_11_group_cycle_without_visited_set_is_rejected_cleanly(self):
        run = self.fresh_reference()
        path = run / "workspace" / "matcher.py"
        text = path.read_text(encoding="utf-8")
        start = text.index("def effective_groups(policy, request):")
        end = text.index("def match_text(", start)
        broken = (
            "def effective_groups(policy, request):\n"
            "    groups = request.get(\"groups\") if isinstance(request, dict) else None\n"
            "    if not isinstance(groups, list):\n"
            "        return set()\n"
            "    parents = policy.get(\"group_parents\") if isinstance(policy, dict) else None\n"
            "    if not isinstance(parents, dict):\n"
            "        parents = {}\n"
            "    result = set()\n"
            "    def visit(name):\n"
            "        result.add(name)\n"
            "        for parent in parents.get(name) or []:\n"
            "            visit(parent)\n"
            "    for name in groups:\n"
            "        visit(name)\n"
            "    return result\n"
            "\n\n"
        )
        path.write_text(text[:start] + broken + text[end:], encoding="utf-8")
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "group_closure_and_new_ops")["passed"])
        self.assertTrue(self.check_by_id(result, "decision_basics")["passed"])

    def test_12_lt_treated_as_lte_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "matcher.py",
            "            return actual < expected\n",
            "            return actual <= expected\n",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "group_closure_and_new_ops")["passed"])
        self.assertTrue(self.check_by_id(result, "condition_operators")["passed"])

    def test_13_gt_treated_as_gte_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "matcher.py",
            "        return actual > expected\n",
            "        return actual >= expected\n",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "group_closure_and_new_ops")["passed"])
        self.assertTrue(self.check_by_id(result, "condition_operators")["passed"])

    def test_14_not_in_with_python_equality_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "matcher.py",
            "        return not any(strict_equal(actual, item) for item in expected)\n",
            "        return actual not in expected\n",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "group_closure_and_new_ops")["passed"])
        self.assertTrue(self.check_by_id(result, "type_safety_edges")["passed"])

    def test_15_not_in_missing_key_treated_as_true_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "matcher.py",
            "    if not present:\n        return False\n",
            "    if not present:\n        return op == \"not_in\"\n",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "group_closure_and_new_ops")["passed"])
        self.assertTrue(self.check_by_id(result, "condition_operators")["passed"])


if __name__ == "__main__":
    unittest.main()
