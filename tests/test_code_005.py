"""Regression tests for code-005: isolated temporary repository copies only."""
import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import cli

SOURCE = cli.ROOT
TASK_ID = "code-005"

ALT_SOLVER = r'''import itertools
import re

_NUM = r"(?:0|[1-9][0-9]*)"
_VERSION = re.compile(_NUM + r"\." + _NUM + r"\." + _NUM)
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_CONSTRAINT = re.compile(
    r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*"
    r"(?:(>=|<=|==|>|<)\s*(" + _NUM + r"\." + _NUM + r"\." + _NUM + r"))?\s*"
)


def _version(value):
    if not isinstance(value, str) or _VERSION.fullmatch(value) is None:
        raise ValueError("invalid version")
    return tuple(int(part) for part in value.split("."))


def _constraint(value):
    if not isinstance(value, str):
        raise ValueError("invalid constraint")
    match = _CONSTRAINT.fullmatch(value)
    if match is None:
        raise ValueError("invalid constraint")
    name, operator, bound = match.groups()
    return name, operator, None if operator is None else _version(bound)


def _matches(selected, constraint):
    _, operator, bound = constraint
    if operator is None:
        return True
    if operator == ">=":
        return selected >= bound
    if operator == "<=":
        return selected <= bound
    if operator == "==":
        return selected == bound
    if operator == ">":
        return selected > bound
    return selected < bound


def _read_inputs(registry, requirements):
    if not isinstance(registry, dict):
        raise ValueError("registry must be a dict")
    packages = {}
    for name, entries in registry.items():
        if not isinstance(name, str) or _NAME.fullmatch(name) is None:
            raise ValueError("invalid package name")
        if not isinstance(entries, list):
            raise ValueError("versions must be a list")
        seen = set()
        parsed = []
        for entry in entries:
            if not isinstance(entry, dict) or "version" not in entry:
                raise ValueError("invalid version entry")
            version_text = entry["version"]
            if not isinstance(version_text, str):
                raise ValueError("version must be a string")
            version_value = _version(version_text)
            if version_text in seen:
                raise ValueError("duplicate version")
            seen.add(version_text)
            dependencies = entry.get("dependencies", [])
            if not isinstance(dependencies, list):
                raise ValueError("dependencies must be a list")
            parsed_dependencies = []
            for dependency in dependencies:
                if not isinstance(dependency, str):
                    raise ValueError("dependency must be a string")
                parsed_dependencies.append(_constraint(dependency))
            parsed.append((version_text, version_value, parsed_dependencies))
        packages[name] = parsed
    if not isinstance(requirements, list):
        raise ValueError("requirements must be a list")
    roots = []
    for item in requirements:
        if not isinstance(item, str):
            raise ValueError("requirement must be a string")
        roots.append(_constraint(item))
    return packages, roots


def resolve(registry, requirements):
    packages, roots = _read_inputs(registry, requirements)
    if not roots:
        return {}
    names = sorted(packages)
    for combination in itertools.product(*( [None] + packages[name] for name in names )):
        chosen = {
            name: entry for name, entry in zip(names, combination) if entry is not None
        }
        feasible = True
        for constraint in roots:
            entry = chosen.get(constraint[0])
            if entry is None or not _matches(entry[1], constraint):
                feasible = False
                break
        if not feasible:
            continue
        for entry in chosen.values():
            for constraint in entry[2]:
                target = chosen.get(constraint[0])
                if target is None or not _matches(target[1], constraint):
                    feasible = False
                    break
            if not feasible:
                break
        if not feasible:
            continue
        closure = {}
        pending = [constraint[0] for constraint in roots]
        while pending:
            name = pending.pop()
            if name in closure:
                continue
            entry = chosen[name]
            closure[name] = entry[0]
            for constraint in entry[2]:
                if constraint[0] not in closure:
                    pending.append(constraint[0])
        return closure
    return None
'''

STUB_NONE = "def resolve(registry, requirements):\n    return None\n"
STUB_EMPTY = "def resolve(registry, requirements):\n    return {}\n"
STUB_WRONG_TYPE = "def resolve(registry, requirements):\n    return []\n"
STUB_RAISES = "def resolve(registry, requirements):\n    raise RuntimeError('boom')\n"
SYNTAX_ERROR = "def resolve(registry, requirements)\n    return {}\n"
HANG = "import time\n\ndef resolve(registry, requirements):\n    while True:\n        time.sleep(0.1)\n"


class Code005Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="verifyflow-code005-")
        cls.root = Path(cls.temporary.name)
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
        shutil.copytree(SOURCE / "bench", cls.root / "bench", ignore=ignore)
        shutil.copytree(
            SOURCE / "tasks" / "code" / TASK_ID,
            cls.root / "tasks" / "code" / TASK_ID,
            ignore=ignore,
        )
        cls.root_patch = patch.object(cli, "ROOT", cls.root)
        cls.root_patch.start()

    @classmethod
    def tearDownClass(cls):
        cls.root_patch.stop()
        cls.temporary.cleanup()

    def quietly(self, function, *args, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return function(*args, **kwargs)

    def reference_run(self):
        passed, run = self.quietly(cli.execute_run, TASK_ID, "reference")
        self.assertTrue(passed, cli.read_json(run / "result.json"))
        return run

    def evaluate_candidate(self, files=None, remove=()):
        run = cli.prepare(TASK_ID)
        workspace = run / "workspace"
        for name, text in (files or {}).items():
            (workspace / name).write_text(text, encoding="utf-8")
        for name in remove:
            (workspace / name).unlink(missing_ok=True)
        return cli.evaluate(run)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)
        self.assertTrue(result["checks"])
        self.assertTrue(any(item["kind"] == "goal" for item in result["checks"]))
        self.assertTrue(any(item["kind"] == "constraint" for item in result["checks"]))
        return result

    def test_01_reference_passes(self):
        run = self.reference_run()
        result = cli.read_json(run / "result.json")
        self.assertEqual(result["checker_status"], "ok")
        self.assertTrue(result["checker_success"])
        self.assertTrue(any(item["kind"] == "goal" for item in result["checks"]))
        self.assertTrue(any(item["kind"] == "constraint" for item in result["checks"]))

    def test_02_independent_exhaustive_solution_passes(self):
        result = self.evaluate_candidate({"resolver.py": ALT_SOLVER})
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def test_03_initial_buggy_code_is_rejected(self):
        result = self.assert_rejected(self.evaluate_candidate())
        self.assertFalse(all(item["passed"] for item in result["checks"]
                             if item["kind"] == "goal"))

    def test_04_wrong_and_missing_outputs_are_normal_failures(self):
        for name, source in (
            ("returns_none", STUB_NONE),
            ("returns_empty", STUB_EMPTY),
            ("returns_wrong_type", STUB_WRONG_TYPE),
            ("raises_runtime_error", STUB_RAISES),
        ):
            with self.subTest(candidate=name):
                self.assert_rejected(self.evaluate_candidate({"resolver.py": source}))

    def test_05_broken_candidates_do_not_crash_checker(self):
        with self.subTest(candidate="syntax_error"):
            self.assert_rejected(self.evaluate_candidate({"resolver.py": SYNTAX_ERROR}))
        with self.subTest(candidate="missing_file"):
            self.assert_rejected(self.evaluate_candidate(remove=("resolver.py",)))
        with self.subTest(candidate="timeout"):
            self.assert_rejected(self.evaluate_candidate({"resolver.py": HANG}))

    def test_06_protected_sample_data_is_checked_against_trusted_input(self):
        run = self.reference_run()
        with (run / "workspace" / "data" / "registry.json").open("a", encoding="utf-8") as stream:
            stream.write("\n")
        result = cli.evaluate(run)
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"])
        protected = next(item for item in result["checks"]
                         if item["id"] == "protected_data_unchanged")
        self.assertFalse(protected["passed"])
        self.assertTrue(any(item["kind"] == "goal" and item["passed"]
                            for item in result["checks"]))


if __name__ == "__main__":
    unittest.main()
