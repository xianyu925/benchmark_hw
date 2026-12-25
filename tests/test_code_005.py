"""Regression tests for code-005 (v6): isolated temporary repository copies.

The task asks for the unique canonical lexicographic optimum under negative
conflict constraints, version features whose dependency lists activate
recursively when requested, and alternatives (AND of OR groups) whose satisfied
options all act like dependency edges.  These tests verify that the reference
and a genuinely different exhaustive implementation pass, while old-style
feasible but non-optimal solvers, greedy/backtracking-broken solvers,
conflict-ignoring solvers, feature/alternative near misses, invalid validators
and corrupted candidates are rejected.  The suite also includes scale cases and
feature-mutex optional-decoy cases that defeat high-version-first search; all
runs are prepared under a temporary copy of the repository.
"""
import contextlib
import copy
import importlib
import importlib.util
import io
import random
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import cli

SOURCE = cli.ROOT
TASK_ID = "code-005"

# A deliberately different correct implementation: exhaustive enumeration of
# the finite assignment space, computing each assignment's deterministic
# least active-feature closure and all satisfied OR options, then choosing the
# maximum normalized vector.  It is not a copy of the reference's descending
# lexicographic DFS.  The module-level flags are mutated by tests to build
# broken variants.
ALT_SOLVER = r'''RETURN_BEST = True
IGNORE_CONFLICTS = False
CROSS_PACKAGE_CONFLICTS = True
VALIDATE_CONFLICT_PACKAGES = "all"
GREEDY_NO_BACKTRACK = False
IGNORE_FEATURES = False
REJECT_FEATURE_SYNTAX = False
FEATURE_UNION = True
FEATURE_TRANSITIVE = True
CHECK_FEATURE_DECLARED = True
VALIDATE_FEATURES = True
HANDLE_ALTERNATIVES = True
VALIDATE_ALTERNATIVES = True
OR_ALL_GROUPS = True
OR_ALL_OPTIONS = True
OR_REQUIRE_FEATURES = True
OR_AS_AND = False
USE_SCALABLE = True

import itertools
import re

_NUM = r"(?:0|[1-9][0-9]*)"
_FEATURE_NAME = r"[a-z][a-z0-9-]*"
_FEATURE_NAME_RE = re.compile(_FEATURE_NAME)
_FEATURE_LIST = (
    r"\[\s*(" + _FEATURE_NAME + r"(?:\s*,\s*" + _FEATURE_NAME + r")*)\s*\]"
)
_VERSION = re.compile(_NUM + r"\." + _NUM + r"\." + _NUM)
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_CONSTRAINT = re.compile(
    r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*"
    r"(?:" + _FEATURE_LIST + r")?\s*"
    r"(?:(>=|<=|==|>|<)\s*(" + _NUM + r"\." + _NUM + r"\." + _NUM + r"))?\s*"
)


def _version(value):
    if not isinstance(value, str) or _VERSION.fullmatch(value) is None:
        raise ValueError("invalid version")
    return tuple(int(part) for part in value.split("."))


def _constraint(value, allow_features=True):
    if not isinstance(value, str):
        raise ValueError("invalid constraint")
    match = _CONSTRAINT.fullmatch(value)
    if match is None:
        raise ValueError("invalid constraint")
    name, feature_text, operator, bound = match.groups()
    if feature_text is None:
        features = frozenset()
    else:
        if not allow_features or REJECT_FEATURE_SYNTAX:
            raise ValueError("feature requests are not allowed here")
        pieces = [piece.strip() for piece in feature_text.split(",")]
        if not pieces or any(_FEATURE_NAME_RE.fullmatch(piece) is None for piece in pieces):
            raise ValueError("invalid feature name")
        features = frozenset(pieces)
    return name, operator, None if operator is None else _version(bound), features


def _matches(selected, constraint):
    _, operator, bound, _ = constraint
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


def _read_requirements(requirements):
    if not isinstance(requirements, list):
        raise ValueError("requirements must be a list")
    roots = []
    for item in requirements:
        if not isinstance(item, str):
            raise ValueError("requirement must be a string")
        roots.append(_constraint(item))
    return roots


def _read_registry(registry, root_names):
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
            text = entry["version"]
            if not isinstance(text, str):
                raise ValueError("version must be a string")
            value = _version(text)
            if text in seen:
                raise ValueError("duplicate version")
            seen.add(text)
            raw_dependencies = entry.get("dependencies", [])
            if not isinstance(raw_dependencies, list):
                raise ValueError("dependencies must be a list")
            dependencies = []
            for raw in raw_dependencies:
                if not isinstance(raw, str):
                    raise ValueError("dependency must be a string")
                dependencies.append(_constraint(raw))
            raw_conflicts = entry.get("conflicts", [])
            conflicts = []
            if VALIDATE_CONFLICT_PACKAGES == "all" or name in root_names:
                if not isinstance(raw_conflicts, list):
                    raise ValueError("conflicts must be a list")
                seen_conflicts = set()
                for raw in raw_conflicts:
                    if not isinstance(raw, str):
                        raise ValueError("conflict must be a string")
                    conflict = _constraint(raw, allow_features=False)
                    if conflict in seen_conflicts:
                        raise ValueError("duplicate conflict")
                    seen_conflicts.add(conflict)
                    conflicts.append(conflict)
            raw_features = entry.get("features", {})
            features = {}
            if VALIDATE_FEATURES:
                if not isinstance(raw_features, dict):
                    raise ValueError("features must be a dict")
                for feature_name, raw_constraints in raw_features.items():
                    if (not isinstance(feature_name, str)
                            or _FEATURE_NAME_RE.fullmatch(feature_name) is None):
                        raise ValueError("invalid feature name")
                    if not isinstance(raw_constraints, list):
                        raise ValueError("feature dependencies must be a list")
                    parsed_constraints = []
                    for raw in raw_constraints:
                        if not isinstance(raw, str):
                            raise ValueError("feature dependency must be a string")
                        parsed_constraints.append(_constraint(raw))
                    features[feature_name] = tuple(parsed_constraints)
            raw_alternatives = entry.get("alternatives", [])
            alternatives = ()
            if VALIDATE_ALTERNATIVES:
                if not isinstance(raw_alternatives, list):
                    raise ValueError("alternatives must be a list")
                groups = []
                for group in raw_alternatives:
                    if not isinstance(group, list) or not group:
                        raise ValueError("alternative group must be a non-empty list")
                    parsed_group = []
                    for raw in group:
                        if not isinstance(raw, str):
                            raise ValueError("alternative option must be a string")
                        parsed_group.append(_constraint(raw))
                    groups.append(tuple(parsed_group))
                alternatives = tuple(groups)
            parsed.append(
                (text, value, tuple(dependencies), tuple(conflicts), features, alternatives)
            )
        packages[name] = parsed
    return packages


def _conflict_compatible(name, entry, chosen):
    if IGNORE_CONFLICTS:
        return True
    for conflict in entry[3]:
        if not CROSS_PACKAGE_CONFLICTS and conflict[0] != name:
            continue
        if conflict[0] == name:
            if _matches(entry[1], conflict):
                return False
        else:
            target = chosen.get(conflict[0])
            if target is not None and _matches(target[1], conflict):
                return False
    for other_name, other in chosen.items():
        for conflict in other[3]:
            if not CROSS_PACKAGE_CONFLICTS and conflict[0] != other_name:
                continue
            if conflict[0] == name and _matches(entry[1], conflict):
                return False
    return True


def _valid(packages, roots, chosen):
    for constraint in roots:
        entry = chosen.get(constraint[0])
        if entry is None or not _matches(entry[1], constraint):
            return False
    for name, entry in chosen.items():
        for constraint in entry[2]:
            target = chosen.get(constraint[0])
            if target is None or not _matches(target[1], constraint):
                return False
        if not _conflict_compatible(name, entry, chosen):
            return False
    if IGNORE_FEATURES:
        reachable = set()
        stack = [constraint[0] for constraint in roots]
        while stack:
            current = stack.pop()
            if current in reachable:
                continue
            entry = chosen.get(current)
            if entry is None:
                return False
            reachable.add(current)
            for constraint in entry[2]:
                if constraint[0] not in reachable:
                    stack.append(constraint[0])
        return reachable == set(chosen)

    constraints = []
    requests = {}
    request_seen = set()

    def add_constraint(constraint, collect_features=True):
        constraints.append(constraint)
        if not collect_features:
            return
        target = constraint[0]
        if FEATURE_UNION:
            requests.setdefault(target, set()).update(constraint[3])
        elif target not in request_seen:
            request_seen.add(target)
            requests.setdefault(target, set()).update(constraint[3])

    for constraint in roots:
        add_constraint(constraint)
    for name, entry in chosen.items():
        for constraint in entry[2]:
            add_constraint(constraint)

    alternatives_active = HANDLE_ALTERNATIVES and VALIDATE_ALTERNATIVES
    satisfied_groups = set()
    satisfied_targets = {}
    if alternatives_active and OR_AS_AND:
        for name, entry in chosen.items():
            for group in entry[5]:
                for option in group:
                    add_constraint(option)
                    satisfied_targets.setdefault(name, []).append(option[0])
    elif alternatives_active:
        for name, entry in chosen.items():
            seen_group_options = set()
            for group_index, group in enumerate(entry[5]):
                if not OR_ALL_GROUPS and group_index != 0:
                    continue
                for option in group:
                    target_name = option[0]
                    target = chosen.get(target_name)
                    if target is None:
                        continue
                    if not _matches(target[1], option):
                        continue
                    if OR_REQUIRE_FEATURES and any(
                            feature not in target[4] for feature in option[3]):
                        continue
                    satisfied_groups.add((name, group_index))
                    if not OR_ALL_OPTIONS and (name, group_index) in seen_group_options:
                        continue
                    seen_group_options.add((name, group_index))
                    satisfied_targets.setdefault(name, []).append(target_name)
                    if OR_REQUIRE_FEATURES:
                        add_constraint(option)

    processed = {name: set() for name in chosen}
    changed = True
    while changed:
        changed = False
        for name, entry in chosen.items():
            features = entry[4]
            for feature in list(requests.get(name, ())):
                if feature not in features:
                    if CHECK_FEATURE_DECLARED:
                        return False
                    continue
                if feature in processed[name]:
                    continue
                processed[name].add(feature)
                changed = True
                for constraint in features[feature]:
                    before = len(requests.get(constraint[0], ()))
                    add_constraint(constraint, FEATURE_TRANSITIVE)
                    if len(requests.get(constraint[0], ())) != before:
                        changed = True

    for constraint in constraints:
        target = chosen.get(constraint[0])
        if target is None or not _matches(target[1], constraint):
            return False
    if CHECK_FEATURE_DECLARED:
        for name in chosen:
            if requests.get(name, set()) - processed[name]:
                return False
    if alternatives_active and not OR_AS_AND:
        for name, entry in chosen.items():
            for group_index in range(len(entry[5])):
                if not OR_ALL_GROUPS and group_index != 0:
                    continue
                if (name, group_index) not in satisfied_groups:
                    return False
    reachable = set()
    stack = [constraint[0] for constraint in roots]
    while stack:
        current = stack.pop()
        if current in reachable:
            continue
        entry = chosen.get(current)
        if entry is None:
            return False
        reachable.add(current)
        for constraint in entry[2]:
            if constraint[0] not in reachable:
                stack.append(constraint[0])
        for feature in processed[current]:
            for constraint in entry[4][feature]:
                if constraint[0] not in reachable:
                    stack.append(constraint[0])
        for target_name in satisfied_targets.get(current, ()):
            if target_name not in reachable:
                stack.append(target_name)
    return reachable == set(chosen)


def _greedy(packages, roots):
    selected = {}
    constraints = {}
    pending = []
    for constraint in roots:
        if constraint[0] not in packages:
            return None
        constraints.setdefault(constraint[0], []).append(constraint)
        if constraint[0] not in pending:
            pending.append(constraint[0])
    while pending:
        name = pending.pop(0)
        if name in selected:
            continue
        allowed = []
        for entry in packages.get(name, []):
            if any(not _matches(entry[1], c) for c in constraints.get(name, [])):
                continue
            if _conflict_compatible(name, entry, selected):
                allowed.append(entry)
        if not allowed:
            return None
        entry = max(allowed, key=lambda item: item[1])
        selected[name] = entry
        for constraint in entry[2]:
            target = constraint[0]
            if target not in packages:
                return None
            if target in selected:
                if not _matches(selected[target][1], constraint):
                    return None
            else:
                constraints.setdefault(target, []).append(constraint)
                if target not in pending:
                    pending.append(target)
    return {name: entry[0] for name, entry in selected.items()}


def _propagate_simple(packages, roots, decisions):
    selected = {
        name: entry for name, entry in decisions.items() if entry is not None
    }
    required = {constraint[0] for constraint in roots}
    constraints = {}
    requests = {}
    for constraint in roots:
        constraints.setdefault(constraint[0], []).append(constraint)
        if constraint[3]:
            requests.setdefault(constraint[0], set()).update(constraint[3])
    forbidden = {}
    for name, entry in selected.items():
        for constraint in entry[2]:
            required.add(constraint[0])
            constraints.setdefault(constraint[0], []).append(constraint)
            if constraint[3]:
                requests.setdefault(constraint[0], set()).update(constraint[3])
        for conflict in entry[3]:
            forbidden.setdefault(conflict[0], []).append(conflict)
    processed = {name: set() for name in selected}
    changed = True
    while changed:
        changed = False
        for name, entry in selected.items():
            declared = entry[4]
            for feature in list(requests.get(name, ())):
                if feature not in declared:
                    return None
                if feature in processed[name]:
                    continue
                processed[name].add(feature)
                changed = True
                for constraint in declared[feature]:
                    required.add(constraint[0])
                    constraints.setdefault(constraint[0], []).append(constraint)
                    if constraint[3]:
                        before = len(requests.get(constraint[0], ()))
                        requests.setdefault(constraint[0], set()).update(constraint[3])
                        if len(requests.get(constraint[0], ())) != before:
                            changed = True
    if any(name not in packages for name in required):
        return None
    domains = {}
    for name, entries in packages.items():
        if name in decisions:
            entry = decisions[name]
            if entry is None:
                if name in required:
                    return None
                domains[name] = [None]
                continue
            if any(not _matches(entry[1], constraint)
                   for constraint in constraints.get(name, ())):
                return None
            if any(_matches(entry[1], conflict)
                   for conflict in forbidden.get(name, ())):
                return None
            if any(feature not in entry[4] for feature in requests.get(name, ())):
                return None
            domains[name] = [entry]
            continue
        allowed = []
        wanted = requests.get(name, set())
        for entry in entries:
            if any(not _matches(entry[1], constraint)
                   for constraint in constraints.get(name, ())):
                continue
            if any(_matches(entry[1], conflict)
                   for conflict in forbidden.get(name, ())):
                continue
            if any(feature not in entry[4] for feature in wanted):
                continue
            allowed.append(entry)
        if name not in required:
            allowed.append(None)
        if not allowed:
            return None
        domains[name] = allowed
    return required, domains


def _feasible_scalable(packages, roots, prefix, names):
    decisions = {}
    for name, value in prefix.items():
        if value is None:
            decisions[name] = None
        else:
            entry = None
            for candidate in packages[name]:
                if candidate[0] == value:
                    entry = candidate
                    break
            if entry is None:
                return False
            decisions[name] = entry
    failed = set()

    def search(decisions):
        state = tuple(sorted(
            (name, None if entry is None else entry[0])
            for name, entry in decisions.items()
        ))
        if state in failed:
            return False
        propagated = _propagate_simple(packages, roots, decisions)
        if propagated is None:
            failed.add(state)
            return False
        required, domains = propagated
        unassigned = [name for name in names if name not in decisions]
        if not unassigned:
            chosen = {
                name: entry for name, entry in decisions.items() if entry is not None
            }
            return _valid(packages, roots, chosen)
        name = min(unassigned, key=lambda item: (len(domains[item]), item))
        values = domains[name]
        ordered = sorted(
            (entry for entry in values if entry is not None),
            key=lambda entry: entry[1],
            reverse=True,
        )
        if name not in required and None in values:
            ordered = [None] + ordered
        for entry in ordered:
            decisions[name] = entry
            if search(decisions):
                return True
            del decisions[name]
        failed.add(state)
        return False

    return search(decisions)


def _scalable_solve(packages, roots):
    names = sorted(packages)
    fixed = {}
    for name in names:
        entries = sorted(packages[name], key=lambda entry: entry[1], reverse=True)
        chosen = False
        for entry in entries:
            prefix = dict(fixed)
            prefix[name] = entry[0]
            if _feasible_scalable(packages, roots, prefix, names):
                fixed[name] = entry[0]
                chosen = True
                break
        if not chosen:
            prefix = dict(fixed)
            prefix[name] = None
            if not _feasible_scalable(packages, roots, prefix, names):
                return None
            fixed[name] = None
    return {name: value for name, value in fixed.items() if value is not None}


def resolve(registry, requirements):
    roots = _read_requirements(requirements)
    root_names = {constraint[0] for constraint in roots}
    packages = _read_registry(registry, root_names)
    if not roots:
        return {}
    if GREEDY_NO_BACKTRACK:
        return _greedy(packages, roots)
    names = sorted(packages)
    space = 1
    for entries in packages.values():
        space *= len(entries) + 1
    if space > 200000 and USE_SCALABLE:
        return _scalable_solve(packages, roots)
    best_key = None
    best = None
    for combination in itertools.product(*([None] + packages[name] for name in names)):
        chosen = {
            name: entry for name, entry in zip(names, combination) if entry is not None
        }
        if not _valid(packages, roots, chosen):
            continue
        mapping = {name: entry[0] for name, entry in chosen.items()}
        if not RETURN_BEST:
            return mapping
        key = tuple(
            (0,) if chosen.get(name) is None else (1,) + chosen[name][1] for name in names
        )
        if best_key is None or key > best_key:
            best_key = key
            best = mapping
    return best
'''

STUB_NONE = "def resolve(registry, requirements):\n    return None\n"
STUB_EMPTY = "def resolve(registry, requirements):\n    return {}\n"
STUB_WRONG_TYPE = "def resolve(registry, requirements):\n    return []\n"
STUB_PARTIAL = "def resolve(registry, requirements):\n    return {'a': '1.0.0'}\n"
STUB_NON_STRING_VALUE = "def resolve(registry, requirements):\n    return {'a': 1}\n"
STUB_RAISES = "def resolve(registry, requirements):\n    raise RuntimeError('boom')\n"
SYNTAX_ERROR = "def resolve(registry, requirements)\n    return {}\n"
IMPORT_ERROR = "raise RuntimeError('import boom')\n"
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
        cls._verify_module = None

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

    def verify_module(self):
        if Code005Tests._verify_module is None:
            path = self.root / "tasks" / "code" / TASK_ID / "verify.py"
            spec = importlib.util.spec_from_file_location("code005_verify_module", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            Code005Tests._verify_module = module
        return Code005Tests._verify_module

    def load_reference_resolver(self):
        run = self.reference_run()
        workspace = run / "workspace"
        saved = {name: sys.modules.pop(name, None) for name in ("versions", "resolver")}
        sys.path.insert(0, str(workspace))
        try:
            module = importlib.import_module("resolver")
        finally:
            sys.path.remove(str(workspace))
            for name in ("resolver", "versions"):
                sys.modules.pop(name, None)
            for name, old in saved.items():
                if old is not None:
                    sys.modules[name] = old
        return module

    def assert_well_formed(self, result):
        checks = result.get("checks")
        self.assertIsInstance(checks, list, result)
        self.assertTrue(checks, result)
        ids = [item.get("id") for item in checks]
        self.assertTrue(all(isinstance(item, str) and item for item in ids), ids)
        self.assertEqual(len(ids), len(set(ids)), ids)
        for item in checks:
            self.assertIn(item.get("kind"), ("goal", "constraint"), item)
            self.assertIsInstance(item.get("passed"), bool, item)
            self.assertIsInstance(item.get("message"), str, item)
        self.assertTrue(any(item["kind"] == "goal" for item in checks), result)
        self.assertTrue(any(item["kind"] == "constraint" for item in checks), result)
        return checks

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)
        self.assert_well_formed(result)
        return result

    def test_01_reference_passes(self):
        run = self.reference_run()
        result = cli.read_json(run / "result.json")
        self.assertEqual(result["checker_status"], "ok")
        self.assertTrue(result["checker_success"])
        checks = self.assert_well_formed(result)
        self.assertTrue(all(item["passed"] for item in checks), checks)

    def test_02_independent_exhaustive_solution_passes(self):
        result = self.evaluate_candidate({"resolver.py": ALT_SOLVER})
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)
        self.assert_well_formed(result)

    def test_03_initial_buggy_code_is_rejected(self):
        result = self.assert_rejected(self.evaluate_candidate())
        self.assertTrue(any(
            item["kind"] == "goal" and not item["passed"] for item in result["checks"]
        ), result)

    def test_04_first_feasible_valid_but_nonoptimal_is_rejected(self):
        source = ALT_SOLVER.replace("RETURN_BEST = True", "RETURN_BEST = False")
        self.assertNotEqual(source, ALT_SOLVER)
        result = self.assert_rejected(self.evaluate_candidate({"resolver.py": source}))
        self.assertTrue(any(
            item["kind"] == "goal" and not item["passed"]
            and "non-optimal" in item["message"]
            for item in result["checks"]
        ), result)

    def test_05_greedy_without_backtracking_is_rejected(self):
        source = ALT_SOLVER.replace(
            "GREEDY_NO_BACKTRACK = False", "GREEDY_NO_BACKTRACK = True"
        )
        self.assertNotEqual(source, ALT_SOLVER)
        result = self.assert_rejected(self.evaluate_candidate({"resolver.py": source}))
        self.assertTrue(any(
            item["kind"] == "goal" and not item["passed"] for item in result["checks"]
        ), result)

    def test_06_conflict_counterexamples_are_rejected(self):
        variants = {
            "ignore_all_conflicts": ALT_SOLVER.replace(
                "IGNORE_CONFLICTS = False", "IGNORE_CONFLICTS = True"
            ),
            "self_conflicts_only": ALT_SOLVER.replace(
                "CROSS_PACKAGE_CONFLICTS = True", "CROSS_PACKAGE_CONFLICTS = False"
            ),
            "validate_root_package_conflicts_only": ALT_SOLVER.replace(
                'VALIDATE_CONFLICT_PACKAGES = "all"',
                'VALIDATE_CONFLICT_PACKAGES = "roots"',
            ),
        }
        for name, source in variants.items():
            self.assertNotEqual(source, ALT_SOLVER, name)
            with self.subTest(candidate=name):
                result = self.assert_rejected(self.evaluate_candidate({"resolver.py": source}))
                self.assertTrue(any(not item["passed"] for item in result["checks"]), result)

    def test_07_old_featureless_solvers_are_rejected(self):
        variants = {
            "v2_ignores_features": ALT_SOLVER.replace(
                "IGNORE_FEATURES = False", "IGNORE_FEATURES = True"
            ),
            "v2_rejects_feature_syntax": ALT_SOLVER.replace(
                "REJECT_FEATURE_SYNTAX = False", "REJECT_FEATURE_SYNTAX = True"
            ),
        }
        for name, source in variants.items():
            self.assertNotEqual(source, ALT_SOLVER, name)
            with self.subTest(candidate=name):
                result = self.assert_rejected(self.evaluate_candidate({"resolver.py": source}))
                self.assertTrue(any(not item["passed"] for item in result["checks"]), result)

    def test_08_feature_near_misses_are_rejected(self):
        variants = {
            "first_feature_request_only": ALT_SOLVER.replace(
                "FEATURE_UNION = True", "FEATURE_UNION = False"
            ),
            "drops_nested_feature_requests": ALT_SOLVER.replace(
                "FEATURE_TRANSITIVE = True", "FEATURE_TRANSITIVE = False"
            ),
            "skips_declared_feature_check": ALT_SOLVER.replace(
                "CHECK_FEATURE_DECLARED = True", "CHECK_FEATURE_DECLARED = False"
            ),
            "skips_feature_validation": ALT_SOLVER.replace(
                "VALIDATE_FEATURES = True", "VALIDATE_FEATURES = False"
            ),
        }
        for name, source in variants.items():
            self.assertNotEqual(source, ALT_SOLVER, name)
            with self.subTest(candidate=name):
                result = self.assert_rejected(self.evaluate_candidate({"resolver.py": source}))
                self.assertTrue(any(not item["passed"] for item in result["checks"]), result)

    def test_09_alternatives_near_misses_are_rejected(self):
        variants = {
            "ignores_alternatives": ALT_SOLVER.replace(
                "HANDLE_ALTERNATIVES = True", "HANDLE_ALTERNATIVES = False"
            ),
            "skips_alternatives_validation": ALT_SOLVER.replace(
                "VALIDATE_ALTERNATIVES = True", "VALIDATE_ALTERNATIVES = False"
            ),
            "only_first_or_group": ALT_SOLVER.replace(
                "OR_ALL_GROUPS = True", "OR_ALL_GROUPS = False"
            ),
            "only_first_satisfied_option": ALT_SOLVER.replace(
                "OR_ALL_OPTIONS = True", "OR_ALL_OPTIONS = False"
            ),
            "ignores_option_feature_requests": ALT_SOLVER.replace(
                "OR_REQUIRE_FEATURES = True", "OR_REQUIRE_FEATURES = False"
            ),
            "treats_or_as_and": ALT_SOLVER.replace(
                "OR_AS_AND = False", "OR_AS_AND = True"
            ),
        }
        for name, source in variants.items():
            self.assertNotEqual(source, ALT_SOLVER, name)
            with self.subTest(candidate=name):
                result = self.assert_rejected(self.evaluate_candidate({"resolver.py": source}))
                self.assertTrue(any(not item["passed"] for item in result["checks"]), result)

    def test_10_wrong_and_missing_outputs_are_normal_failures(self):
        for name, source in (
            ("returns_none", STUB_NONE),
            ("returns_empty", STUB_EMPTY),
            ("returns_wrong_type", STUB_WRONG_TYPE),
            ("returns_partial_mapping", STUB_PARTIAL),
            ("returns_non_string_value", STUB_NON_STRING_VALUE),
            ("raises_runtime_error", STUB_RAISES),
        ):
            with self.subTest(candidate=name):
                self.assert_rejected(self.evaluate_candidate({"resolver.py": source}))

    def test_11_broken_candidates_do_not_crash_checker(self):
        with self.subTest(candidate="syntax_error"):
            self.assert_rejected(self.evaluate_candidate({"resolver.py": SYNTAX_ERROR}))
        with self.subTest(candidate="import_error"):
            self.assert_rejected(self.evaluate_candidate({"resolver.py": IMPORT_ERROR}))
        with self.subTest(candidate="missing_file"):
            self.assert_rejected(self.evaluate_candidate(remove=("resolver.py",)))
        with self.subTest(candidate="timeout"):
            self.assert_rejected(self.evaluate_candidate({"resolver.py": HANG}))

    def test_12_protected_sample_data_is_checked_against_trusted_input(self):
        run = self.reference_run()
        with (run / "workspace" / "data" / "registry.json").open("a", encoding="utf-8") as stream:
            stream.write("\n")
        result = cli.evaluate(run)
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"])
        self.assert_well_formed(result)
        protected = next(item for item in result["checks"]
                         if item["id"] == "protected_data_unchanged")
        self.assertFalse(protected["passed"])
        self.assertTrue(any(item["kind"] == "goal" and item["passed"]
                            for item in result["checks"]))

    def test_13_verifier_explicit_expectations_match_independent_oracle(self):
        verify = self.verify_module()
        featured_valid = 0
        alternative_valid = 0
        for case in verify._explicit_valid_cases():
            with self.subTest(case=case["id"]):
                oracle = verify._optimum(case["registry"], case["requirements"])
                self.assertEqual(oracle, case["expected"])
                self.assertTrue(verify._solution_ok(
                    case["registry"], case["requirements"], case["expected"]
                ))
                if any(
                    "features" in entry
                    for entries in case["registry"].values()
                    for entry in entries
                ):
                    featured_valid += 1
                if any(
                    "alternatives" in entry
                    for entries in case["registry"].values()
                    for entry in entries
                ):
                    alternative_valid += 1
        self.assertGreaterEqual(featured_valid, 8)
        self.assertGreaterEqual(alternative_valid, 8)
        for case in verify._explicit_unsat_cases():
            with self.subTest(case=case["id"]):
                self.assertIsNone(
                    verify._optimum(case["registry"], case["requirements"])
                )
        large_cases = verify._large_cases()
        self.assertEqual(len(large_cases), 7)
        large_sat = large_unsat = 0
        for case in large_cases:
            with self.subTest(case=case["id"]):
                self.assertTrue(case.get("certified"))
                self.assertGreaterEqual(len(case["registry"]), 20)
                self.assertLessEqual(len(case["registry"]), 35)
                space = 1
                for entries in case["registry"].values():
                    self.assertGreaterEqual(len(entries), 2)
                    self.assertLessEqual(len(entries), 4)
                    space *= len(entries) + 1
                self.assertGreaterEqual(space, 3 ** 20)
                if case["expected"] is None:
                    large_unsat += 1
                else:
                    large_sat += 1
                    self.assertTrue(verify._solution_ok(
                        case["registry"], case["requirements"], case["expected"]
                    ))
        self.assertEqual(large_sat, 6)
        self.assertEqual(large_unsat, 1)

    def test_14_random_small_registries_with_features_and_alternatives_agree(self):
        verify = self.verify_module()
        resolver = self.load_reference_resolver()
        rng = random.Random(20261225)
        pool = ["1.0.0", "1.2.0", "1.10.0", "2.0.0"]
        names = ["p0", "p1", "p2", "p3"]
        feature_pool = ["f", "g", "h"]
        sat = unsat = 0
        feature_cases = 0
        alternative_cases = 0

        def make_constraint(target_pool, allow_features=True):
            target = rng.choice(target_pool)
            text = target
            if allow_features and rng.random() < 0.25:
                chosen_features = rng.sample(feature_pool, rng.randint(1, 2))
                text += "[" + ",".join(chosen_features) + "]"
            operator = rng.choice([None, ">=", ">", "<=", "<", "=="])
            if operator is not None:
                text += operator + rng.choice(pool)
            return text

        for index in range(500):
            registry = {}
            for name in rng.sample(names, len(names)):
                versions = rng.sample(pool, rng.randint(1, 3))
                entries = []
                for version in versions:
                    dependencies = [
                        make_constraint(names + ["ghost"])
                        for _ in range(rng.randint(0, 2))
                    ]
                    item = {"version": version, "dependencies": dependencies}
                    if rng.random() < 0.5:
                        feature_names = rng.sample(feature_pool, rng.randint(1, 2))
                        item["features"] = {
                            feature: [
                                make_constraint(names + ["ghost"])
                                for _ in range(rng.randint(0, 2))
                            ]
                            for feature in feature_names
                        }
                    if rng.random() < 0.4:
                        item["alternatives"] = [
                            [
                                make_constraint(names + ["ghost"])
                                for _ in range(rng.randint(1, 2))
                            ]
                            for _ in range(rng.randint(1, 2))
                        ]
                    if rng.random() < 0.35:
                        conflicts = []
                        seen = set()
                        for _ in range(rng.randint(1, 2)):
                            text = make_constraint(
                                names + ["ghost"], allow_features=False
                            )
                            if text not in seen:
                                seen.add(text)
                                conflicts.append(text)
                        if conflicts:
                            item["conflicts"] = conflicts
                    entries.append(item)
                registry[name] = entries
            requirements = [make_constraint(names) for _ in range(rng.randint(0, 2))]
            if any(
                "features" in entry
                for entries in registry.values()
                for entry in entries
            ) or any(
                "[" in text
                for entries in registry.values()
                for entry in entries
                for text in entry.get("dependencies", [])
            ) or any("[" in text for text in requirements):
                feature_cases += 1
            if any(
                "alternatives" in entry
                for entries in registry.values()
                for entry in entries
            ):
                alternative_cases += 1
            expected = verify._optimum(registry, requirements)
            before_registry = copy.deepcopy(registry)
            before_requirements = copy.deepcopy(requirements)
            observable = resolver.resolve(registry, requirements)
            with self.subTest(index=index):
                self.assertEqual(observable, expected)
                if expected is not None:
                    self.assertTrue(verify._solution_ok(
                        registry, requirements, observable
                    ))
                self.assertEqual(registry, before_registry)
                self.assertEqual(requirements, before_requirements)
            if expected is None:
                unsat += 1
            else:
                sat += 1
        self.assertGreater(sat, 0)
        self.assertGreater(unsat, 0)
        self.assertGreaterEqual(feature_cases, 100)
        self.assertGreaterEqual(alternative_cases, 150)
        self.assertEqual(sat + unsat, 500)

    def test_15_no_pruning_exhaustive_search_times_out_as_normal_failure(self):
        source = ALT_SOLVER.replace("USE_SCALABLE = True", "USE_SCALABLE = False")
        self.assertNotEqual(source, ALT_SOLVER)
        result = self.assert_rejected(self.evaluate_candidate({"resolver.py": source}))
        self.assertTrue(any(
            "timeout" in item["message"].lower() for item in result["checks"]
        ), result)


if __name__ == "__main__":
    unittest.main()
