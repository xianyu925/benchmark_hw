"""Trusted property-based verifier for the canonical dependency-version optimizer.

The verifier never trusts an arbitrary feasible assignment.  For every
satisfiable case it independently enumerates the finite assignment space and
computes the unique canonical optimum (lexicographically largest vector over
sorted package names, where "missing" is smaller than any version triple).
The candidate's returned mapping must be legal AND exactly equal to that
independent optimum.  Conflicts are validated across the whole registry and
enforced as negative constraints.
"""
import copy
import itertools
import json
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from bench.checks import check, inputs_unchanged

PROTECTED = ["data/registry.json", "data/requirements.json"]

_NUM = r"(?:0|[1-9][0-9]*)"
_FEATURE_NAME = r"[a-z][a-z0-9-]*"
_FEATURE_NAME_RE = re.compile(_FEATURE_NAME)
_FEATURE_LIST = (
    r"\[\s*(" + _FEATURE_NAME + r"(?:\s*,\s*" + _FEATURE_NAME + r")*)\s*\]"
)
_VERSION_RE = re.compile(_NUM + r"\." + _NUM + r"\." + _NUM)
_CONSTRAINT_RE = re.compile(
    r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*"
    r"(?:" + _FEATURE_LIST + r")?\s*"
    r"(?:(>=|<=|==|>|<)\s*(" + _NUM + r"\." + _NUM + r"\." + _NUM + r"))?\s*"
)

RUNNER = r'''import contextlib
import copy
import io
import json
import sys
from pathlib import Path

workspace, cases_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
output = Path(out_path)


def emit(record):
    with output.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def canon(value):
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    except BaseException:
        return None


sys.path.insert(0, workspace)
try:
    import resolver
except BaseException as exc:
    emit({"fatal": "import_failed", "error": type(exc).__name__})
    raise SystemExit(0)

for case in json.loads(Path(cases_path).read_text(encoding="utf-8")):
    registry = copy.deepcopy(case["registry"])
    requirements = copy.deepcopy(case["requirements"])
    before_registry = canon(registry)
    before_requirements = canon(requirements)
    record = {"id": case["id"]}
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            value = resolver.resolve(registry, requirements)
    except BaseException as exc:
        record["status"] = "error"
        record["error"] = type(exc).__name__
        record["is_value_error"] = isinstance(exc, ValueError)
    else:
        if value is None:
            record["status"] = "none"
        elif isinstance(value, dict) and all(
                isinstance(key, str) and isinstance(item, str) for key, item in value.items()):
            record["status"] = "dict"
            record["value"] = {key: item for key, item in value.items()}
        else:
            record["status"] = "bad_type"
            record["type_name"] = type(value).__name__
    record["mutated"] = (before_registry != canon(registry)) or (
        before_requirements != canon(requirements))
    emit(record)
'''


def _pkg(*entries):
    """Build a version-entry list.

    A string entry is a dependency-free version.  A tuple is
    (version, dependencies[, conflicts[, features[, alternatives]]]); falsy
    optional lists are omitted, while supplied features/alternatives
    structures are copied verbatim.
    """
    result = []
    for entry in entries:
        if isinstance(entry, str):
            result.append({"version": entry})
            continue
        version = entry[0]
        dependencies = entry[1] if len(entry) > 1 else []
        item = {"version": version}
        if dependencies:
            item["dependencies"] = list(dependencies)
        if len(entry) > 2 and entry[2]:
            item["conflicts"] = list(entry[2])
        if len(entry) > 3 and entry[3] is not None:
            item["features"] = {
                feature: list(constraints)
                for feature, constraints in entry[3].items()
            }
        if len(entry) > 4 and entry[4] is not None:
            item["alternatives"] = [list(group) for group in entry[4]]
        result.append(item)
    return result


def _parse_version(text):
    if not isinstance(text, str) or _VERSION_RE.fullmatch(text) is None:
        raise ValueError("bad version")
    return tuple(int(part) for part in text.split("."))


def _parse_constraint(text, allow_features=True):
    if not isinstance(text, str):
        raise ValueError("bad constraint")
    match = _CONSTRAINT_RE.fullmatch(text)
    if match is None:
        raise ValueError("bad constraint")
    name, feature_text, operator, bound = match.groups()
    if feature_text is None:
        features = frozenset()
    else:
        if not allow_features:
            raise ValueError("feature requests are not allowed in conflicts")
        pieces = [piece.strip() for piece in feature_text.split(",")]
        if not pieces or any(_FEATURE_NAME_RE.fullmatch(piece) is None for piece in pieces):
            raise ValueError("bad feature name")
        features = frozenset(pieces)
    return name, operator, (None if operator is None else _parse_version(bound)), features


def _matches(version_tuple, constraint):
    _, operator, bound, _ = constraint
    if operator is None:
        return True
    if operator == ">=":
        return version_tuple >= bound
    if operator == "<=":
        return version_tuple <= bound
    if operator == "==":
        return version_tuple == bound
    if operator == ">":
        return version_tuple > bound
    return version_tuple < bound


def _version_map(registry):
    return {
        name: {entry["version"]: entry for entry in entries}
        for name, entries in registry.items()
    }


def _parse_case(registry, requirements):
    """Parse raw valid inputs into tuples used by the independent oracle."""
    names = sorted(registry)
    by_name = {}
    for name in names:
        by_name[name] = {}
        for entry in registry[name]:
            version = entry["version"]
            by_name[name][version] = (
                _parse_version(version),
                tuple(_parse_constraint(text) for text in entry.get("dependencies", [])),
                tuple(
                    _parse_constraint(text, allow_features=False)
                    for text in entry.get("conflicts", [])
                ),
                {
                    feature: tuple(_parse_constraint(text) for text in constraints)
                    for feature, constraints in entry.get("features", {}).items()
                },
                tuple(
                    tuple(_parse_constraint(text) for text in group)
                    for group in entry.get("alternatives", [])
                ),
            )
    roots = tuple(_parse_constraint(text) for text in requirements)
    return names, by_name, roots


def _assignment_ok(data, assignment):
    """Validate one full version assignment, features, and OR alternatives."""
    names, by_name, roots = data
    for name, version in assignment.items():
        if name not in by_name or version not in by_name[name]:
            return False
    constraints = []
    requests = {}

    def add_constraint(constraint):
        constraints.append(constraint)
        if constraint[3]:
            requests.setdefault(constraint[0], set()).update(constraint[3])

    for constraint in roots:
        add_constraint(constraint)
    for name, version in assignment.items():
        for dependency in by_name[name][version][1]:
            add_constraint(dependency)

    # An OR option is satisfied when its target is selected, its version matches
    # and every requested feature is declared by the target version.  Every
    # satisfied option (not just one per group) acts like a dependency: it
    # contributes its feature requests and its target edge.
    satisfied_groups = set()
    satisfied_targets = {}
    for name, version in assignment.items():
        parsed = by_name[name][version]
        for group_index, group in enumerate(parsed[4]):
            for option in group:
                target_name = option[0]
                target_version = assignment.get(target_name)
                if target_version is None:
                    continue
                target = by_name[target_name][target_version]
                if not _matches(target[0], option):
                    continue
                if any(feature not in target[3] for feature in option[3]):
                    continue
                satisfied_groups.add((name, group_index))
                satisfied_targets.setdefault(name, []).append(target_name)
                add_constraint(option)

    processed = {name: set() for name in assignment}
    changed = True
    while changed:
        changed = False
        for name in assignment:
            declared = by_name[name][assignment[name]][3]
            for feature in list(requests.get(name, ())):
                if feature not in declared:
                    return False
                if feature in processed[name]:
                    continue
                processed[name].add(feature)
                changed = True
                for dependency in declared[feature]:
                    before = len(requests.get(dependency[0], ()))
                    add_constraint(dependency)
                    if len(requests.get(dependency[0], ())) != before:
                        changed = True

    for name in assignment:
        if requests.get(name, set()) - processed[name]:
            return False
    for name, version in assignment.items():
        for group_index in range(len(by_name[name][version][4])):
            if (name, group_index) not in satisfied_groups:
                return False
    for constraint in constraints:
        target = assignment.get(constraint[0])
        if target is None:
            return False
        parsed = by_name.get(constraint[0], {}).get(target)
        if parsed is None or not _matches(parsed[0], constraint):
            return False
    reachable = set()
    stack = [constraint[0] for constraint in roots]
    while stack:
        name = stack.pop()
        if name in reachable:
            continue
        if name not in assignment:
            return False
        reachable.add(name)
        parsed = by_name[name][assignment[name]]
        for dependency in parsed[1]:
            if dependency[0] not in reachable:
                stack.append(dependency[0])
        for feature in processed[name]:
            for dependency in parsed[3][feature]:
                if dependency[0] not in reachable:
                    stack.append(dependency[0])
        for target_name in satisfied_targets.get(name, ()):
            if target_name not in reachable:
                stack.append(target_name)
    if reachable != set(assignment):
        return False
    for name, version in assignment.items():
        for conflict in by_name[name][version][2]:
            target = assignment.get(conflict[0])
            if target is not None and _matches(by_name[conflict[0]][target][0], conflict):
                return False
    return True


def _solution_ok(registry, requirements, solution):
    """Check root/dependency/conflict/feature/closure invariants."""
    if not isinstance(solution, dict):
        return False
    for name, selected in solution.items():
        if not isinstance(name, str) or not isinstance(selected, str):
            return False
    return _assignment_ok(_parse_case(registry, requirements), solution)


def _optimum(registry, requirements):
    """Independent exhaustive oracle for the canonical lexicographic optimum.

    Enumerates the full finite assignment space (selected version or absent per
    package).  For each assignment it computes the deterministic least
    active-feature closure and checks roots, ordinary/feature dependencies,
    conflicts and exact reachability.  It returns the lexicographically largest
    vector (absent is smaller than any registered version) or None.  This uses
    a different algorithm from the reference solver's greedy prefix fixing +
    forward feasibility search.
    """
    data = _parse_case(registry, requirements)
    names, by_name, roots = data
    tuples = {
        name: {version: parsed[0] for version, parsed in versions.items()}
        for name, versions in by_name.items()
    }
    choices = [[None] + list(by_name[name]) for name in names]
    best_key = None
    best = None
    for combination in itertools.product(*choices):
        assignment = {
            name: version for name, version in zip(names, combination) if version is not None
        }
        if not _assignment_ok(data, assignment):
            continue
        key = tuple(
            (0,) if assignment.get(name) is None else (1,) + tuples[name][assignment[name]]
            for name in names
        )
        if best_key is None or key > best_key:
            best_key = key
            best = dict(assignment)
    return best


def _explicit_valid_cases():
    return [
        {"id": "empty_problem", "registry": {}, "requirements": [], "expected": {}},
        {
            "id": "numeric_version_ordering",
            "registry": {"alpha": _pkg("1.2.0", "1.10.0")},
            "requirements": ["alpha>1.2.0"],
            "expected": {"alpha": "1.10.0"},
        },
        {
            "id": "downgrade_shared_for_root",
            "registry": {
                "app": _pkg(
                    ("2.0.0", ["shared>=2.0.0"]),
                    ("1.5.0", ["shared<2.0.0"]),
                    ("1.0.0", ["shared<2.0.0"]),
                ),
                "plugin": _pkg(("1.0.0", ["shared<2.0.0"])),
                "shared": _pkg("2.0.0", "1.5.0", "1.0.0"),
            },
            "requirements": ["app>=1.0.0", "plugin"],
            "expected": {"app": "1.5.0", "plugin": "1.0.0", "shared": "1.5.0"},
        },
        {
            "id": "two_layer_backtracking",
            "registry": {
                "app": _pkg(("2.0.0", ["mid>=1.0.0"])),
                "mid": _pkg(
                    ("2.0.0", ["leaf>=2.0.0"]),
                    ("1.5.0", ["leaf<2.0.0"]),
                ),
                "leaf": _pkg("2.0.0", "1.0.0"),
            },
            "requirements": ["app", "mid<2.0.0"],
            "expected": {"app": "2.0.0", "leaf": "1.0.0", "mid": "1.5.0"},
        },
        {
            "id": "consistent_cycle",
            "registry": {
                "a": _pkg(("2.0.0", ["b>=2.0.0"]), ("1.0.0", ["b>=1.0.0"])),
                "b": _pkg(
                    ("2.0.0", ["a>=2.0.0"]),
                    ("1.5.0", ["a<2.0.0"]),
                    ("1.0.0", ["a>=1.0.0"]),
                ),
            },
            "requirements": ["a"],
            "expected": {"a": "2.0.0", "b": "2.0.0"},
        },
        {
            "id": "self_dependency",
            "registry": {
                "p": _pkg(
                    ("2.0.0", ["p<2.0.0"]),
                    ("1.5.0", ["p<=1.0.0"]),
                    ("1.0.0", ["p>=1.0.0"]),
                ),
            },
            "requirements": ["p"],
            "expected": {"p": "1.0.0"},
        },
        {
            "id": "diamond_shared",
            "registry": {
                "a": _pkg(("1.0.0", ["shared>=1.0.0", "shared<2.0.0"])),
                "b": _pkg(("1.0.0", ["shared>=1.5.0"])),
                "shared": _pkg("2.0.0", "1.5.0", "1.0.0"),
            },
            "requirements": ["a", "b"],
            "expected": {"a": "1.0.0", "b": "1.0.0", "shared": "1.5.0"},
        },
        {
            "id": "duplicate_roots",
            "registry": {
                "x": _pkg(
                    ("2.0.0", ["y>=1.0.0"]),
                    ("1.0.0", ["y<2.0.0"]),
                ),
                "y": _pkg("2.0.0", "1.0.0"),
            },
            "requirements": ["x>=1.0.0", "x", "x<=2.0.0", "y"],
            "expected": {"x": "2.0.0", "y": "2.0.0"},
        },
        {
            "id": "conflict_basic",
            "registry": {
                "a": _pkg(("2.0.0", [], ["b>=1.0.0"]), "1.0.0"),
                "b": _pkg("2.0.0", "1.0.0"),
            },
            "requirements": ["a", "b"],
            "expected": {"a": "1.0.0", "b": "2.0.0"},
        },
        {
            "id": "conflict_cross_package",
            "registry": {
                "a": _pkg(
                    ("2.0.0", ["b>=1.0.0"], ["b>=2.0.0"]),
                    ("1.0.0", ["b>=1.0.0"]),
                ),
                "b": _pkg("2.0.0", "1.0.0"),
            },
            "requirements": ["a"],
            "expected": {"a": "2.0.0", "b": "1.0.0"},
        },
        {
            "id": "conflict_self",
            "registry": {"a": _pkg(("2.0.0", [], ["a>=2.0.0"]), "1.0.0")},
            "requirements": ["a"],
            "expected": {"a": "1.0.0"},
        },
        {
            "id": "conflict_unknown_target_no_effect",
            "registry": {
                "a": _pkg(("2.0.0", [], ["ghost>=1.0.0"]), "1.0.0"),
            },
            "requirements": ["a"],
            "expected": {"a": "2.0.0"},
        },
        {
            "id": "conflict_unselected_no_effect",
            "registry": {
                "a": _pkg(("2.0.0", [], ["b"]), "1.0.0"),
                "b": _pkg("2.0.0", "1.0.0"),
            },
            "requirements": ["a"],
            "expected": {"a": "2.0.0"},
        },
        {
            "id": "conflict_transitive_dependency",
            "registry": {
                "a": _pkg(("2.0.0", ["b>=1.0.0", "c>=1.0.0"])),
                "b": _pkg(("2.0.0", [], ["c>=2.0.0"]), "1.0.0"),
                "c": _pkg("2.0.0", "1.0.0"),
            },
            "requirements": ["a"],
            "expected": {"a": "2.0.0", "b": "2.0.0", "c": "1.0.0"},
        },
        {
            "id": "closure_introduces_earlier_name",
            "registry": {
                "a": _pkg("1.0.0"),
                "z": _pkg("2.0.0", ("1.0.0", ["a>=1.0.0"])),
            },
            "requirements": ["z"],
            "expected": {"a": "1.0.0", "z": "1.0.0"},
        },
        {
            "id": "earlier_name_dominates_later_root",
            "registry": {
                "alpha": _pkg("2.0.0", "1.0.0"),
                "zeta": _pkg(
                    ("2.0.0", ["alpha<2.0.0"]),
                    ("1.0.0", ["alpha>=1.0.0"]),
                ),
            },
            "requirements": ["zeta", "alpha"],
            "expected": {"alpha": "2.0.0", "zeta": "1.0.0"},
        },
        {
            "id": "conflict_earlier_package_dominates",
            "registry": {
                "lib": _pkg(("2.0.0", [], ["plugin>=2.0.0"]), "1.0.0"),
                "plugin": _pkg(
                    ("2.0.0", ["lib>=1.0.0"]),
                    ("1.0.0", ["lib>=1.0.0"]),
                ),
            },
            "requirements": ["plugin"],
            "expected": {"lib": "2.0.0", "plugin": "1.0.0"},
        },
        {
            "id": "medium_tradeoff_chain",
            "registry": {
                "a": _pkg(("2.0.0", [], ["h>=2.0.0"]), "1.0.0"),
                "b": _pkg("2.0.0", "1.0.0"),
                "c": _pkg(
                    ("2.0.0", ["e>=1.0.0"], ["a>=2.0.0"]),
                    ("1.0.0", ["e>=1.0.0"]),
                ),
                "d": _pkg(
                    ("2.0.0", ["f>=1.0.0", "g>=1.0.0"], ["b>=2.0.0"]),
                    ("1.0.0", ["f>=1.0.0", "g>=1.0.0"]),
                ),
                "e": _pkg("2.0.0", "1.0.0"),
                "f": _pkg(("2.0.0", [], ["g>=2.0.0"]), "1.0.0"),
                "g": _pkg("2.0.0", "1.0.0"),
                "h": _pkg(
                    ("2.0.0", ["a>=1.0.0", "b>=1.0.0"]),
                    ("1.0.0", ["a>=1.0.0", "b>=1.0.0", "c>=1.0.0", "d>=1.0.0"]),
                ),
            },
            "requirements": ["h"],
            "expected": {
                "a": "2.0.0", "b": "2.0.0", "c": "1.0.0", "d": "1.0.0",
                "e": "2.0.0", "f": "2.0.0", "g": "1.0.0", "h": "1.0.0",
            },
        },
        {
            "id": "root_feature_activates_dependency",
            "registry": {
                "a": _pkg(
                    "2.0.0",
                    ("1.0.0", [], [], {"net": ["b>=1.0.0"]}),
                ),
                "b": _pkg("2.0.0", "1.0.0"),
            },
            "requirements": ["a[net]"],
            "expected": {"a": "1.0.0", "b": "2.0.0"},
        },
        {
            "id": "feature_union_from_two_dependencies",
            "registry": {
                "b": _pkg(("1.0.0", ["shared[f1]"])),
                "c": _pkg(("1.0.0", ["shared[f2]"])),
                "shared": _pkg(
                    ("2.0.0", [], [], {"f1": ["x>=1.0.0"], "f2": ["y>=1.0.0"]}),
                    ("1.5.0", [], [], {"f1": ["x>=1.0.0"]}),
                ),
                "x": _pkg("1.0.0"),
                "y": _pkg("1.0.0"),
            },
            "requirements": ["b", "c"],
            "expected": {
                "b": "1.0.0", "c": "1.0.0", "shared": "2.0.0",
                "x": "1.0.0", "y": "1.0.0",
            },
        },
        {
            "id": "nested_feature_requests",
            "registry": {
                "a": _pkg(("1.0.0", [], [], {"net": ["b[tls]>=1.0.0"]})),
                "b": _pkg(("2.0.0", [], [], {"tls": ["c>=1.0.0"]}), "1.0.0"),
                "c": _pkg("1.0.0"),
            },
            "requirements": ["a[net]"],
            "expected": {"a": "1.0.0", "b": "2.0.0", "c": "1.0.0"},
        },
        {
            "id": "cyclic_self_feature_requests",
            "registry": {
                "p": _pkg(
                    "2.0.0",
                    ("1.0.0", [], [], {"a": ["p[b]"], "b": ["p[a]"]}),
                ),
            },
            "requirements": ["p[a]"],
            "expected": {"p": "1.0.0"},
        },
        {
            "id": "feature_dependency_conflict_downgrade",
            "registry": {
                "p": _pkg(
                    ("2.0.0", [], [], {"f": ["shared>=2.0.0"], "g": ["shared<2.0.0"]}),
                    ("1.5.0", [], [], {"f": ["shared>=2.0.0"], "g": ["shared<2.0.0"]}),
                    ("1.0.0", [], [], {"f": ["shared>=1.0.0"], "g": ["shared<2.0.0"]}),
                ),
                "shared": _pkg("2.0.0", "1.5.0", "1.0.0"),
            },
            "requirements": ["p[f,g]"],
            "expected": {"p": "1.0.0", "shared": "1.5.0"},
        },
        {
            "id": "feature_dependency_conflict_interaction",
            "registry": {
                "a": _pkg(
                    ("2.0.0", [], [], {"extra": ["b>=2.0.0"]}),
                    ("1.0.0", [], [], {"extra": ["b>=1.0.0"]}),
                ),
                "b": _pkg(
                    ("2.0.0", [], ["a>=2.0.0"]),
                    "1.0.0",
                ),
            },
            "requirements": ["a[extra]"],
            "expected": {"a": "1.0.0", "b": "2.0.0"},
        },
        {
            "id": "unrequested_features_inactive",
            "registry": {
                "a": _pkg(
                    ("2.0.0", [], [], {"unused": ["ghost>=1.0.0"]}),
                    "1.0.0",
                ),
            },
            "requirements": ["a"],
            "expected": {"a": "2.0.0"},
        },
        {
            "id": "feature_whitespace_and_duplicate_requests",
            "registry": {
                "a": _pkg(
                    ("2.0.0", [], [], {"f": [], "g": []}),
                    "1.0.0",
                ),
            },
            "requirements": [" a [ f , g, f ] >= 1.0.0 ", "a[g]"],
            "expected": {"a": "2.0.0"},
        },
        {
            "id": "feature_request_to_earlier_package",
            "registry": {
                "a": _pkg(
                    ("2.0.0", [], [], {"f": ["c>=1.0.0"]}),
                    "1.0.0",
                ),
                "b": _pkg(("1.0.0", [], [], {"start": ["a[f]>=1.0.0"]})),
                "c": _pkg("1.0.0"),
            },
            "requirements": ["b[start]"],
            "expected": {"a": "2.0.0", "b": "1.0.0", "c": "1.0.0"},
        },
        {
            "id": "or_options_trade_with_conflict",
            "registry": {
                "a": _pkg(("1.0.0", [], [], None, [["c>=1.0.0", "b>=1.0.0"]])),
                "b": _pkg(("2.0.0", [], ["c>=1.0.0"]), "1.0.0"),
                "c": _pkg("2.0.0"),
            },
            "requirements": ["a"],
            "expected": {"a": "1.0.0", "b": "2.0.0"},
        },
        {
            "id": "or_multiple_groups_tradeoff",
            "registry": {
                "a": _pkg(
                    ("1.0.0", [], [], None, [
                        ["b>=1.0.0", "c>=1.0.0"],
                        ["d>=1.0.0", "e>=1.0.0"],
                    ])
                ),
                "b": _pkg(("1.0.0", [], ["d>=1.0.0"])),
                "c": _pkg("1.0.0"),
                "d": _pkg("1.0.0"),
                "e": _pkg("1.0.0"),
            },
            "requirements": ["a"],
            "expected": {
                "a": "1.0.0", "b": "1.0.0", "c": "1.0.0", "e": "1.0.0",
            },
        },
        {
            "id": "or_option_features_activate_dependencies",
            "registry": {
                "a": _pkg(
                    ("1.0.0", [], [], None, [["b[tls]>=1.0.0", "c>=1.0.0"]])
                ),
                "b": _pkg(
                    ("2.0.0", [], ["c>=1.0.0"], {"tls": ["d>=1.0.0"]}),
                    "1.0.0",
                ),
                "c": _pkg("1.0.0"),
                "d": _pkg("1.0.0"),
            },
            "requirements": ["a"],
            "expected": {"a": "1.0.0", "b": "2.0.0", "d": "1.0.0"},
        },
        {
            "id": "or_extra_package_improves_vector",
            "registry": {
                "a": _pkg(
                    ("1.0.0", [], [], None, [
                        ["b>=1.0.0", "b>=1.0.0", "c>=1.0.0"],
                    ])
                ),
                "b": _pkg("1.0.0"),
                "c": _pkg("1.0.0"),
            },
            "requirements": ["a"],
            "expected": {"a": "1.0.0", "b": "1.0.0", "c": "1.0.0"},
        },
        {
            "id": "or_high_version_requires_branch",
            "registry": {
                "a": _pkg(
                    ("2.0.0", [], [], None, [["b>=2.0.0"]]),
                    "1.0.0",
                ),
                "b": _pkg("2.0.0", "1.0.0"),
            },
            "requirements": ["a"],
            "expected": {"a": "2.0.0", "b": "2.0.0"},
        },
        {
            "id": "or_ordinary_dependency_conflicts_with_option",
            "registry": {
                "a": _pkg(
                    ("2.0.0", ["c>=2.0.0"], [], None, [["b>=1.0.0"]]),
                    ("1.0.0", ["c>=1.0.0"], [], None, [["b>=1.0.0"]]),
                ),
                "b": _pkg("2.0.0", "1.0.0"),
                "c": _pkg(("2.0.0", [], ["b>=1.0.0"]), "1.0.0"),
            },
            "requirements": ["a"],
            "expected": {"a": "1.0.0", "b": "2.0.0", "c": "1.0.0"},
        },
        {
            "id": "or_self_reference",
            "registry": {
                "p": _pkg(("1.0.0", [], [], None, [["p>=1.0.0"]])),
            },
            "requirements": ["p"],
            "expected": {"p": "1.0.0"},
        },
        {
            "id": "or_mutual_cycle",
            "registry": {
                "a": _pkg(("1.0.0", [], [], None, [["b>=1.0.0"]])),
                "b": _pkg(("1.0.0", [], [], None, [["a>=1.0.0"]])),
            },
            "requirements": ["a"],
            "expected": {"a": "1.0.0", "b": "1.0.0"},
        },
        {
            "id": "feature_cycle_optional_participant",
            "registry": {
                "b": _pkg(("1.0.0", [], [], {"f": ["e>=1.0.0"]})),
                "e": _pkg(("1.0.0", ["b[f]"])),
            },
            "requirements": ["b"],
            "expected": {"b": "1.0.0", "e": "1.0.0"},
        },
        {
            "id": "alternatives_empty_list_allowed",
            "registry": {"a": _pkg(("1.0.0", [], [], None, []))},
            "requirements": ["a"],
            "expected": {"a": "1.0.0"},
        },
    ]


def _explicit_unsat_cases():
    return [
        {
            "id": "missing_root",
            "registry": {"known": _pkg("1.0.0")},
            "requirements": ["ghost>=1.0.0"],
        },
        {
            "id": "root_range_numeric",
            "registry": {"alpha": _pkg("1.2.0", "1.3.0")},
            "requirements": ["alpha>=1.10.0"],
        },
        {
            "id": "diamond_conflict",
            "registry": {
                "a": _pkg(("1.0.0", ["shared>=2.0.0"])),
                "b": _pkg(("1.0.0", ["shared<2.0.0"])),
                "shared": _pkg("1.0.0", "2.0.0"),
            },
            "requirements": ["a", "b"],
        },
        {
            "id": "cycle_conflict",
            "registry": {
                "a": _pkg(("1.0.0", ["b>=2.0.0"])),
                "b": _pkg(("1.0.0", ["a>=2.0.0"])),
            },
            "requirements": ["a"],
        },
        {
            "id": "self_conflict",
            "registry": {"p": _pkg(("1.0.0", ["p>=2.0.0"]))},
            "requirements": ["p"],
        },
        {
            "id": "missing_transitive",
            "registry": {"app": _pkg(("1.0.0", ["ghost>=1.0.0"]))},
            "requirements": ["app"],
        },
        {
            "id": "multi_root_conflict",
            "registry": {"x": _pkg("1.0.0", "2.0.0")},
            "requirements": ["x>=2.0.0", "x<2.0.0"],
        },
        {
            "id": "only_conflicting_versions",
            "registry": {
                "a": _pkg(("2.0.0", ["b==2.0.0"]), ("1.0.0", ["b==1.0.0"])),
                "b": _pkg(("2.0.0", ["a==1.0.0"]), ("1.0.0", ["a==2.0.0"])),
            },
            "requirements": ["a>=1.0.0"],
        },
        {
            "id": "conflict_self_only_version",
            "registry": {"p": _pkg(("2.0.0", [], ["p>=2.0.0"]))},
            "requirements": ["p"],
        },
        {
            "id": "conflict_root_forced",
            "registry": {
                "a": _pkg(("2.0.0", [], ["b>=2.0.0"])),
                "b": _pkg("2.0.0", "1.0.0"),
            },
            "requirements": ["a", "b>=2.0.0"],
        },
        {
            "id": "conflict_cross_package_cycle",
            "registry": {
                "a": _pkg(("2.0.0", ["b>=1.0.0"], ["b>=1.0.0"])),
                "b": _pkg(("2.0.0", ["a>=1.0.0"])),
            },
            "requirements": ["a"],
        },
        {
            "id": "conflict_unconstrained_target_required",
            "registry": {
                "a": _pkg(("2.0.0", [], ["b"])),
                "b": _pkg("1.0.0"),
            },
            "requirements": ["a", "b"],
        },
        {
            "id": "conflict_transitive_unsat",
            "registry": {
                "a": _pkg(("2.0.0", ["b>=1.0.0"], ["c>=1.0.0"])),
                "b": _pkg(("1.0.0", ["c>=1.0.0"])),
                "c": _pkg("1.0.0"),
            },
            "requirements": ["a"],
        },
        {
            "id": "undeclared_requested_feature",
            "registry": {
                "a": _pkg(("2.0.0", [], [], {"x": []}), "1.0.0"),
            },
            "requirements": ["a[y]"],
        },
        {
            "id": "feature_missing_target_package",
            "registry": {
                "a": _pkg(("1.0.0", [], [], {"x": ["ghost>=1.0.0"]})),
            },
            "requirements": ["a[x]"],
        },
        {
            "id": "feature_cycle_requests_undeclared",
            "registry": {
                "p": _pkg(("1.0.0", [], [], {"a": ["p[b]"]})),
            },
            "requirements": ["p[a]"],
        },
        {
            "id": "feature_dependencies_conflict",
            "registry": {
                "a": _pkg(
                    ("1.0.0", [], [], {"x": ["b>=2.0.0"], "y": ["b<2.0.0"]})
                ),
                "b": _pkg("2.0.0", "1.0.0"),
            },
            "requirements": ["a[x,y]"],
        },
        {
            "id": "feature_dependency_conflicts_with_declaring_package",
            "registry": {
                "a": _pkg(
                    ("2.0.0", [], ["b>=2.0.0"], {"x": ["b>=2.0.0"]})
                ),
                "b": _pkg("2.0.0", "1.0.0"),
            },
            "requirements": ["a[x]"],
        },
        {
            "id": "feature_request_undeclared_on_dependency",
            "registry": {
                "a": _pkg(("1.0.0", [], [], {"x": ["b[y]>=1.0.0"]})),
                "b": _pkg("1.0.0"),
            },
            "requirements": ["a[x]"],
        },
        {
            "id": "or_unsatisfied_group",
            "registry": {
                "a": _pkg(("1.0.0", [], [], None, [["b>=2.0.0"]])),
                "b": _pkg("1.0.0"),
            },
            "requirements": ["a"],
        },
        {
            "id": "or_option_target_missing",
            "registry": {
                "a": _pkg(("1.0.0", [], [], None, [["ghost>=1.0.0"]])),
            },
            "requirements": ["a"],
        },
        {
            "id": "or_option_target_blocked_by_conflict",
            "registry": {
                "a": _pkg(("1.0.0", [], [], None, [["b>=1.0.0"]])),
                "b": _pkg(("2.0.0", [], ["a>=1.0.0"])),
            },
            "requirements": ["a"],
        },
        {
            "id": "or_option_feature_undeclared",
            "registry": {
                "a": _pkg(("1.0.0", [], [], None, [["b[tls]>=1.0.0"]])),
                "b": _pkg("1.0.0"),
            },
            "requirements": ["a"],
        },
        {
            "id": "or_multiple_groups_one_unsat",
            "registry": {
                "a": _pkg(
                    ("1.0.0", [], [], None, [["b>=1.0.0"], ["c>=2.0.0"]])
                ),
                "b": _pkg("1.0.0"),
                "c": _pkg("1.0.0"),
            },
            "requirements": ["a"],
        },
        {
            "id": "or_self_reference_unsatisfied",
            "registry": {
                "a": _pkg(("1.0.0", [], [], None, [["a>=2.0.0"]])),
            },
            "requirements": ["a"],
        },
        {
            "id": "or_cycle_unsatisfied",
            "registry": {
                "a": _pkg(("1.0.0", [], [], None, [["b>=1.0.0"]])),
                "b": _pkg(("1.0.0", [], [], None, [["a>=2.0.0"]])),
            },
            "requirements": ["a"],
        },
        {
            "id": "or_only_version_ordinary_dep_conflicts",
            "registry": {
                "a": _pkg(
                    ("2.0.0", ["c>=2.0.0"], [], None, [["b>=1.0.0"]])
                ),
                "b": _pkg("1.0.0"),
                "c": _pkg(("2.0.0", [], ["b>=1.0.0"])),
            },
            "requirements": ["a"],
        },
    ]


def _large_cases():
    """Deterministic large cases with expectations proven by construction.

    The suite has seven cases, each with 20-24 packages and 2-4 versions per
    package; every complete assignment space is greater than 3**20.  The
    expectations below are derived from the visible structure (documented per
    case), NOT by running the candidate or by treating the reference answer as
    an oracle; the exhaustive oracle is intentionally not called on these
    cases.
    """
    cases = []

    # L1: 24 packages.  p00 is a root with 2.0.0/1.0.0.  root 2.0.0 requires
    # p00<2.0.0 while root 1.0.0 requires p00>=1.0.0, and both require
    # p01==1.0.0.  The p01..p22 1.0.0 chain forces all following packages to
    # 1.0.0 (the 2.0.0 chain is never entered).  Lexicographically p00=2.0.0
    # beats p00=1.0.0, so root must be 1.0.0; that assignment is unique optimal.
    registry = {"p00": _pkg("2.0.0", "1.0.0")}
    for index in range(1, 23):
        high = {"version": "2.0.0"}
        low = {"version": "1.0.0"}
        if index < 22:
            high["dependencies"] = [f"p{index + 1:02d}==2.0.0"]
            low["dependencies"] = [f"p{index + 1:02d}==1.0.0"]
        registry[f"p{index:02d}"] = [high, low]
    registry["root"] = [
        {"version": "2.0.0", "dependencies": ["p01==1.0.0", "p00<2.0.0"]},
        {"version": "1.0.0", "dependencies": ["p01==1.0.0", "p00>=1.0.0"]},
    ]
    expected = {"p00": "2.0.0", "root": "1.0.0"}
    expected.update({f"p{index:02d}": "1.0.0" for index in range(1, 23)})
    cases.append({
        "id": "large_lexicographic_chain",
        "registry": registry,
        "requirements": ["p00", "root"],
        "expected": expected,
        "certified": True,
    })

    # L2: 24 packages and no solution.  Any root version requires b00>=1.0.0
    # and b01==1.0.0; b01 is therefore selected at 1.0.0.  Both registered b00
    # versions declare conflicts ["b01>=1.0.0"], which the selected b01
    # satisfies.  b00 is mandatory, so every root branch is contradictory.
    # The remaining package versions cannot help; the proof only needs the
    # five stated constraints, while naive enumeration still sees 3**24.
    registry = {
        "b00": [
            {"version": "2.0.0", "conflicts": ["b01>=1.0.0"]},
            {"version": "1.0.0", "conflicts": ["b01>=1.0.0"]},
        ]
    }
    for index in range(1, 23):
        high = {"version": "2.0.0"}
        low = {"version": "1.0.0"}
        if index < 22:
            high["dependencies"] = [f"b{index + 1:02d}==2.0.0"]
            low["dependencies"] = [f"b{index + 1:02d}==1.0.0"]
        registry[f"b{index:02d}"] = [high, low]
    root_dependencies = ["b00>=1.0.0", "b01==1.0.0"]
    registry["root"] = [
        {"version": "2.0.0", "dependencies": root_dependencies},
        {"version": "1.0.0", "dependencies": root_dependencies},
    ]
    cases.append({
        "id": "large_conflict_unsat",
        "registry": registry,
        "requirements": ["root"],
        "expected": None,
        "certified": True,
    })

    # L3: 24 packages with features + alternatives.  a00 2.0.0 requires
    # f01==1.0.0, whose 1.0.0 chain forces f02..f20 to 1.0.0, and has one OR
    # group with options b00[tls]>=1.0.0 and c00>=1.0.0.  b00 2.0.0 declares
    # feature tls -> d00>=1.0.0 and conflicts with c00>=1.0.0.  Choosing
    # b00 2.0.0 and activating tls selects d00 2.0.0 and forbids c00; that
    # beats the c00 branch lexicographically at b00.  a00 2.0.0 beats 1.0.0
    # (which has no alternatives), so the unique optimum is as listed.
    registry = {
        "a00": [
            {
                "version": "2.0.0",
                "dependencies": ["f01==1.0.0"],
                "alternatives": [["b00[tls]>=1.0.0", "c00>=1.0.0"]],
            },
            {"version": "1.0.0", "dependencies": ["f01==1.0.0"]},
        ],
        "b00": [
            {
                "version": "2.0.0",
                "conflicts": ["c00>=1.0.0"],
                "features": {"tls": ["d00>=1.0.0"]},
            },
            {"version": "1.0.0"},
        ],
        "c00": _pkg("2.0.0", "1.0.0"),
        "d00": _pkg("2.0.0", "1.0.0"),
    }
    for index in range(1, 21):
        high = {"version": "2.0.0"}
        low = {"version": "1.0.0"}
        if index < 20:
            high["dependencies"] = [f"f{index + 1:02d}==2.0.0"]
            low["dependencies"] = [f"f{index + 1:02d}==1.0.0"]
        registry[f"f{index:02d}"] = [high, low]
    expected = {"a00": "2.0.0", "b00": "2.0.0", "d00": "2.0.0"}
    expected.update({f"f{index:02d}": "1.0.0" for index in range(1, 21)})
    cases.append({
        "id": "large_features_alternatives",
        "registry": registry,
        "requirements": ["a00"],
        "expected": expected,
        "certified": True,
    })

    # L4: 24 packages with a dependency cycle and conflicts.  The 23 c-packages
    # form one cycle for each version: 2.0.0 -> ... -> c00==2.0.0 and the same
    # for 1.0.0.  a00 2.0.0 conflicts with the mandatory root c00 (any version
    # satisfies c00>=1.0.0), so a00 is forced to 1.0.0; then c00=2.0.0 and the
    # whole cycle at 2.0.0 is feasible and lexicographically maximal.
    registry = {
        "a00": [
            {"version": "2.0.0", "conflicts": ["c00>=1.0.0"]},
            {"version": "1.0.0"},
        ]
    }
    for index in range(23):
        following = f"c{(index + 1) % 23:02d}"
        registry[f"c{index:02d}"] = [
            {"version": "2.0.0", "dependencies": [f"{following}==2.0.0"]},
            {"version": "1.0.0", "dependencies": [f"{following}==1.0.0"]},
        ]
    expected = {"a00": "1.0.0"}
    expected.update({f"c{index:02d}": "2.0.0" for index in range(23)})
    cases.append({
        "id": "large_cycle_conflicts",
        "registry": registry,
        "requirements": ["a00", "c00"],
        "expected": expected,
        "certified": True,
    })

    # L5-L7: three layers of the feature-mutex optional-decoy family.  a_root
    # is required and its alternatives group contains a_req plus k optional
    # decoys.  Every a_req version declares f0 and f1, with feature dependencies
    # f0 -> a_dep>=3.0.0 and f1 -> a_dep<3.0.0.  Each decoy has two versions
    # whose ordinary dependency requests a_req[f0] (even index) or a_req[f1]
    # (odd index).  a_dep, a_req, a_root are roots.  Lexicographically a_dep
    # highest is 4.0.0, which satisfies f0 but not f1; a_req 4.0.0 and a_root
    # 2.0.0 follow.  Thus every even decoy can be selected at its highest
    # 2.0.0 (its f0 request is satisfied), while every odd decoy is forced
    # MISSING (its f1 request would contradict a_dep 4.0.0).  This is unique
    # optimal, but the optional decoys are reachable through the a_root
    # alternatives group, so a high-version-first search explores a symmetric
    # choice for all of them before discovering the f0/f1 contradiction.
    # The g-packages are root-required equalities to 1.0.0: they only raise the
    # assignment space to 3**20 for the smaller layers (and are trivial to
    # propagate).  All three cases have exactly 20 packages and 2-4 versions.
    def mutex_case(k, filler_count):
        decoys = [f"d{index:02d}" for index in range(k)]
        version_texts = ["4.0.0", "3.0.0", "2.0.0", "1.0.0"]
        registry = {
            "a_root": [
                {"version": "2.0.0", "alternatives": [["a_req>=1.0.0"] + decoys]},
                {"version": "1.0.0", "alternatives": [["a_req>=1.0.0"] + decoys]},
            ],
            "a_req": [
                {
                    "version": version,
                    "features": {
                        "f0": ["a_dep>=3.0.0"],
                        "f1": ["a_dep<3.0.0"],
                    },
                }
                for version in version_texts
            ],
            "a_dep": [{"version": version} for version in version_texts],
        }
        for index, decoy in enumerate(decoys):
            feature = "f0" if index % 2 == 0 else "f1"
            registry[decoy] = [
                {"version": "2.0.0", "dependencies": [f"a_req[{feature}]"]},
                {"version": "1.0.0", "dependencies": [f"a_req[{feature}]"]},
            ]
        requirements = ["a_root", "a_req", "a_dep"]
        for index in range(filler_count):
            name = f"g{index:02d}"
            registry[name] = [{"version": version} for version in version_texts]
            requirements.append(f"{name}==1.0.0")
        expected = {"a_dep": "4.0.0", "a_req": "4.0.0", "a_root": "2.0.0"}
        for index in range(0, k, 2):
            expected[f"d{index:02d}"] = "2.0.0"
        for index in range(filler_count):
            expected[f"g{index:02d}"] = "1.0.0"
        return registry, requirements, expected

    for case_id, k, filler_count in (
        ("large_feature_mutex_k10", 10, 7),
        ("large_feature_mutex_k12", 12, 5),
        ("large_feature_mutex_k17", 17, 0),
    ):
        registry, requirements, expected = mutex_case(k, filler_count)
        cases.append({
            "id": case_id,
            "registry": registry,
            "requirements": requirements,
            "expected": expected,
            "certified": True,
        })

    return cases


def _invalid_cases():
    valid_registry = {"p": _pkg("1.0.0")}
    return [
        {"id": "version_two_parts", "registry": {"p": _pkg("1.0")}, "requirements": []},
        {"id": "version_leading_zero", "registry": {"p": _pkg("01.2.3")}, "requirements": []},
        {"id": "version_prerelease", "registry": {"p": _pkg("1.0.0-beta")}, "requirements": []},
        {"id": "duplicate_version", "registry": {"p": _pkg("1.0.0", "1.0.0")}, "requirements": []},
        {
            "id": "bad_dependency_operator",
            "registry": {"p": _pkg(("1.0.0", ["q~=1.0.0"]))},
            "requirements": [],
        },
        {
            "id": "dependencies_not_list",
            "registry": {"p": [{"version": "1.0.0", "dependencies": "q>=1.0.0"}]},
            "requirements": [],
        },
        {"id": "bad_root_operator", "registry": valid_registry, "requirements": ["p=>1.0.0"]},
        {"id": "root_not_string", "registry": valid_registry, "requirements": [123]},
        {"id": "requirements_not_list", "registry": valid_registry, "requirements": "p"},
        {"id": "registry_not_dict", "registry": [], "requirements": []},
        {"id": "bad_registry_name", "registry": {"bad name": _pkg("1.0.0")}, "requirements": []},
        {"id": "missing_version_key", "registry": {"p": [{"dependencies": []}]}, "requirements": []},
        {
            "id": "leading_zero_in_requirement",
            "registry": valid_registry,
            "requirements": ["p>=1.00.0"],
        },
        {
            "id": "dependency_not_string",
            "registry": {"p": _pkg(("1.0.0", [7]))},
            "requirements": [],
        },
        {"id": "bad_requirement_name", "registry": valid_registry, "requirements": ["-p"]},
        {"id": "version_entry_not_dict", "registry": {"p": ["1.0.0"]}, "requirements": []},
        {"id": "registry_package_not_list", "registry": {"p": {"version": "1.0.0"}}, "requirements": []},
        {"id": "unselected_invalid_entry", "registry": {"p": _pkg("1.0.0"), "q": _pkg("0.1")}, "requirements": ["p"]},
        {
            "id": "conflicts_not_list",
            "registry": {"p": [{"version": "1.0.0", "conflicts": "q>=1.0.0"}]},
            "requirements": [],
        },
        {
            "id": "conflicts_null",
            "registry": {"p": [{"version": "1.0.0", "conflicts": None}]},
            "requirements": [],
        },
        {
            "id": "conflict_element_not_string",
            "registry": {"p": [{"version": "1.0.0", "conflicts": [7]}]},
            "requirements": [],
        },
        {
            "id": "bad_conflict_operator",
            "registry": {"p": [{"version": "1.0.0", "conflicts": ["q~=1.0.0"]}]},
            "requirements": [],
        },
        {
            "id": "bad_conflict_version",
            "registry": {"p": [{"version": "1.0.0", "conflicts": ["q>=1.0"]}]},
            "requirements": [],
        },
        {
            "id": "bad_conflict_name",
            "registry": {"p": [{"version": "1.0.0", "conflicts": ["-q>=1.0.0"]}]},
            "requirements": [],
        },
        {
            "id": "conflict_leading_zero",
            "registry": {"p": [{"version": "1.0.0", "conflicts": ["q>=1.00.0"]}]},
            "requirements": [],
        },
        {
            "id": "duplicate_conflict_exact",
            "registry": {"p": [{"version": "1.0.0", "conflicts": ["q>=1.0.0", "q>=1.0.0"]}]},
            "requirements": [],
        },
        {
            "id": "duplicate_conflict_whitespace",
            "registry": {"p": [{"version": "1.0.0", "conflicts": ["q>=1.0.0", " q >= 1.0.0 "]}]},
            "requirements": [],
        },
        {
            "id": "duplicate_conflict_unselected_version",
            "registry": {
                "p": _pkg("1.0.0"),
                "q": _pkg("1.0.0", ("2.0.0", [], ["r>=1.0.0", "r>=1.0.0"])),
            },
            "requirements": ["p"],
        },
        {
            "id": "unselected_bad_conflict_operator",
            "registry": {
                "p": _pkg("1.0.0"),
                "q": [{"version": "1.0.0", "conflicts": ["r~=1.0.0"]}],
            },
            "requirements": ["p"],
        },
        {
            "id": "unselected_bad_conflict_type",
            "registry": {
                "p": _pkg("1.0.0"),
                "q": [{"version": "1.0.0", "conflicts": [7]}],
            },
            "requirements": ["p"],
        },
        {
            "id": "registered_version_with_bad_conflicts",
            "registry": {
                "p": _pkg(("2.0.0", [], ["r>=1.0.0", "r>=1.0.0"]), "1.0.0"),
            },
            "requirements": ["p<2.0.0"],
        },
        {
            "id": "features_not_dict",
            "registry": {"p": [{"version": "1.0.0", "features": ["f"]}]},
            "requirements": [],
        },
        {
            "id": "features_null",
            "registry": {"p": [{"version": "1.0.0", "features": None}]},
            "requirements": [],
        },
        {
            "id": "feature_name_uppercase",
            "registry": {"p": [{"version": "1.0.0", "features": {"F": []}}]},
            "requirements": [],
        },
        {
            "id": "feature_name_leading_digit",
            "registry": {"p": [{"version": "1.0.0", "features": {"1f": []}}]},
            "requirements": [],
        },
        {
            "id": "feature_name_underscore",
            "registry": {"p": [{"version": "1.0.0", "features": {"f_g": []}}]},
            "requirements": [],
        },
        {
            "id": "feature_name_empty",
            "registry": {"p": [{"version": "1.0.0", "features": {"": []}}]},
            "requirements": [],
        },
        {
            "id": "feature_value_not_list",
            "registry": {"p": [{"version": "1.0.0", "features": {"f": "b>=1.0.0"}}]},
            "requirements": [],
        },
        {
            "id": "feature_value_dict",
            "registry": {
                "p": [{"version": "1.0.0", "features": {"f": {"b": ">=1.0.0"}}}]
            },
            "requirements": [],
        },
        {
            "id": "feature_dependency_not_string",
            "registry": {"p": [{"version": "1.0.0", "features": {"f": [7]}}]},
            "requirements": [],
        },
        {
            "id": "feature_dependency_bad_constraint",
            "registry": {
                "p": [{"version": "1.0.0", "features": {"f": ["b~=1.0.0"]}}]
            },
            "requirements": [],
        },
        {
            "id": "feature_dependency_bad_requested_name",
            "registry": {
                "p": [{"version": "1.0.0", "features": {"f": ["b[G]>=1.0.0"]}}]
            },
            "requirements": [],
        },
        {
            "id": "unselected_bad_features_type",
            "registry": {
                "p": _pkg("1.0.0"),
                "q": [{"version": "1.0.0", "features": ["f"]}],
            },
            "requirements": ["p"],
        },
        {
            "id": "unselected_bad_feature_name",
            "registry": {
                "p": _pkg("1.0.0"),
                "q": [{"version": "1.0.0", "features": {"Bad": []}}],
            },
            "requirements": ["p"],
        },
        {
            "id": "unselected_bad_feature_value",
            "registry": {
                "p": _pkg("1.0.0"),
                "q": [{"version": "1.0.0", "features": {"f": "b>=1.0.0"}}],
            },
            "requirements": ["p"],
        },
        {
            "id": "unselected_bad_feature_constraint",
            "registry": {
                "p": _pkg("1.0.0"),
                "q": [{"version": "1.0.0", "features": {"f": ["b~=1.0.0"]}}],
            },
            "requirements": ["p"],
        },
        {
            "id": "conflict_with_feature_request",
            "registry": {
                "p": [{"version": "1.0.0", "conflicts": ["b[f]>=1.0.0"]}]
            },
            "requirements": [],
        },
        {
            "id": "conflict_with_feature_unconstrained",
            "registry": {"p": [{"version": "1.0.0", "conflicts": ["b[f]"]}]},
            "requirements": [],
        },
        {
            "id": "conflict_with_feature_whitespace",
            "registry": {
                "p": [{"version": "1.0.0", "conflicts": [" b [ f ] >= 1.0.0 "]}]
            },
            "requirements": [],
        },
        {
            "id": "requirement_empty_feature_list",
            "registry": valid_registry,
            "requirements": ["p[]"],
        },
        {
            "id": "requirement_bad_feature_name",
            "registry": valid_registry,
            "requirements": ["p[F]"],
        },
        {
            "id": "requirement_unclosed_feature_list",
            "registry": valid_registry,
            "requirements": ["p[f"],
        },
        {
            "id": "requirement_feature_trailing_comma",
            "registry": valid_registry,
            "requirements": ["p[f,]"],
        },
        {
            "id": "requirement_feature_leading_comma",
            "registry": valid_registry,
            "requirements": ["p[,f]"],
        },
        {
            "id": "requirement_feature_double_comma",
            "registry": valid_registry,
            "requirements": ["p[f,,g]"],
        },
        {
            "id": "requirement_feature_space_separated",
            "registry": valid_registry,
            "requirements": ["p[f g]"],
        },
        {
            "id": "requirement_feature_bad_version",
            "registry": valid_registry,
            "requirements": ["p[f]>=01.0.0"],
        },
        {
            "id": "dependency_bad_feature_name",
            "registry": {
                "p": [{"version": "1.0.0", "dependencies": ["q[F]>=1.0.0"]}]
            },
            "requirements": [],
        },
        {
            "id": "dependency_empty_feature_list",
            "registry": {
                "p": [{"version": "1.0.0", "dependencies": ["q[]>=1.0.0"]}]
            },
            "requirements": [],
        },
        {
            "id": "alternatives_not_list",
            "registry": {
                "p": [{"version": "1.0.0", "alternatives": "b>=1.0.0"}]
            },
            "requirements": [],
        },
        {
            "id": "alternatives_null",
            "registry": {"p": [{"version": "1.0.0", "alternatives": None}]},
            "requirements": [],
        },
        {
            "id": "alternatives_dict",
            "registry": {
                "p": [{"version": "1.0.0", "alternatives": {"b": []}}]
            },
            "requirements": [],
        },
        {
            "id": "alternatives_group_not_list",
            "registry": {
                "p": [{"version": "1.0.0", "alternatives": ["b>=1.0.0"]}]
            },
            "requirements": [],
        },
        {
            "id": "alternatives_group_empty",
            "registry": {"p": [{"version": "1.0.0", "alternatives": [[]]}]},
            "requirements": [],
        },
        {
            "id": "alternatives_group_null",
            "registry": {"p": [{"version": "1.0.0", "alternatives": [None]}]},
            "requirements": [],
        },
        {
            "id": "alternatives_group_element_not_string",
            "registry": {"p": [{"version": "1.0.0", "alternatives": [[7]]}]},
            "requirements": [],
        },
        {
            "id": "alternatives_bad_constraint",
            "registry": {
                "p": [{"version": "1.0.0", "alternatives": [["b~=1.0.0"]]}]
            },
            "requirements": [],
        },
        {
            "id": "alternatives_bad_feature_name",
            "registry": {
                "p": [{"version": "1.0.0", "alternatives": [["b[F]>=1.0.0"]]}]
            },
            "requirements": [],
        },
        {
            "id": "alternatives_empty_feature_list",
            "registry": {
                "p": [{"version": "1.0.0", "alternatives": [["b[]"]]}]
            },
            "requirements": [],
        },
        {
            "id": "unselected_bad_alternatives_type",
            "registry": {
                "p": _pkg("1.0.0"),
                "q": [{"version": "1.0.0", "alternatives": "b>=1.0.0"}],
            },
            "requirements": ["p"],
        },
        {
            "id": "unselected_bad_alternatives_empty_group",
            "registry": {
                "p": _pkg("1.0.0"),
                "q": [{"version": "1.0.0", "alternatives": [[]]}],
            },
            "requirements": ["p"],
        },
        {
            "id": "unselected_bad_alternatives_constraint",
            "registry": {
                "p": _pkg("1.0.0"),
                "q": [{"version": "1.0.0", "alternatives": [["b~=1.0.0"]]}],
            },
            "requirements": ["p"],
        },
        {
            "id": "unselected_bad_alternatives_feature",
            "registry": {
                "p": _pkg("1.0.0"),
                "q": [{"version": "1.0.0", "alternatives": [["b[F]"]]}],
            },
            "requirements": ["p"],
        },
    ]


def _random_cases(seed=5005, sat_target=10, unsat_target=8):
    rng = random.Random(seed)
    pool = ["1.0.0", "1.2.0", "1.10.0", "2.0.0"]
    names = ["p0", "p1", "p2", "p3"]
    feature_pool = ["f", "g", "h"]

    def make_constraint(target_pool, allow_features=True):
        target = rng.choice(target_pool)
        text = target
        if allow_features and rng.random() < 0.30:
            features = rng.sample(feature_pool, rng.randint(1, 2))
            text += "[" + ",".join(features) + "]"
        operator = rng.choice([None, ">=", ">", "<=", "<", "=="])
        if operator is not None:
            text += operator + rng.choice(pool)
        return text

    def make_registry():
        registry = {}
        for name in rng.sample(names, len(names)):
            versions = rng.sample(pool, rng.randint(1, 3))
            entries = []
            for version in versions:
                dependencies = [
                    make_constraint(names + ["ghost"]) for _ in range(rng.randint(0, 2))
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
                if rng.random() < 0.35:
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
                        text = make_constraint(names + ["ghost"], allow_features=False)
                        if text not in seen:
                            seen.add(text)
                            conflicts.append(text)
                    if conflicts:
                        item["conflicts"] = conflicts
                entries.append(item)
            registry[name] = entries
        roots = [make_constraint(names) for _ in range(rng.randint(1, 2))]
        return registry, roots

    satisfied, unsatisfied = [], []
    attempts = 0
    while (len(satisfied) < sat_target or len(unsatisfied) < unsat_target) and attempts < 1500:
        attempts += 1
        registry, roots = make_registry()
        if len(unsatisfied) < unsat_target and rng.random() < 0.35:
            roots = roots + ["p0>=2.0.0", "p0<2.0.0"]
        expected = _optimum(registry, roots)
        if expected is None:
            if len(unsatisfied) < unsat_target:
                unsatisfied.append({"registry": registry, "requirements": roots})
        else:
            if len(satisfied) < sat_target:
                satisfied.append({
                    "registry": registry, "requirements": roots, "expected": expected,
                })
    fallback_registry = {
        "p0": _pkg(
            ("2.0.0", [], [], {"net": ["p1>=1.0.0"]}, [["p1>=1.0.0"]]),
            ("1.0.0", [], [], {"net": ["p1>=1.0.0"]}, [["p1>=1.0.0"]]),
        ),
        "p1": _pkg("2.0.0", "1.0.0"),
    }
    fallback_roots = ["p0[net]"]
    fallback_expected = _optimum(fallback_registry, fallback_roots)
    while len(satisfied) < sat_target:
        satisfied.append({
            "registry": copy.deepcopy(fallback_registry),
            "requirements": list(fallback_roots),
            "expected": copy.deepcopy(fallback_expected),
        })
    while len(unsatisfied) < unsat_target:
        unsatisfied.append({
            "registry": copy.deepcopy(fallback_registry),
            "requirements": ["p0[missing]"],
        })
    sat_cases = [{"id": f"random_sat_{index}", **case} for index, case in enumerate(satisfied, 1)]
    unsat_cases = [
        {"id": f"random_unsat_{index}", **case} for index, case in enumerate(unsatisfied, 1)
    ]
    return sat_cases, unsat_cases


def _read_records(path):
    records = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return records
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and isinstance(record.get("id"), str):
            records.setdefault(record["id"], record)
        elif isinstance(record, dict) and record.get("fatal"):
            records["__fatal__"] = record
    return records


def _describe(record):
    if record is None:
        return "no result was produced"
    status = record.get("status")
    if status == "error":
        return "raised " + str(record.get("error", "an exception"))
    if status == "none":
        return "returned None"
    if status == "dict":
        return "returned a mapping that is not the canonical optimum"
    if status == "bad_type":
        return "returned a value of type " + str(record.get("type_name", "unknown"))
    return "produced an unexpected result record"


def _run_candidate(workspace, cases, timeout=8):
    info = {"timed_out": False, "returncode": None, "records": {}, "readback": False}
    # Never expose oracle expectations to the candidate: it only receives the
    # public case inputs (id, registry, requirements).
    public_cases = [
        {"id": case["id"], "registry": case["registry"], "requirements": case["requirements"]}
        for case in cases
    ]
    with tempfile.TemporaryDirectory(prefix="verifyflow-code005-", ignore_cleanup_errors=True) as tmp:
        temporary = Path(tmp)
        cases_path = temporary / "cases.json"
        output_path = temporary / "candidate.jsonl"
        runner_path = temporary / "runner.py"
        cases_path.write_text(json.dumps(public_cases, ensure_ascii=False), encoding="utf-8")
        runner_path.write_text(RUNNER, encoding="utf-8")
        command = [
            sys.executable, "-B", str(runner_path), str(workspace), str(cases_path), str(output_path)
        ]
        try:
            completed = subprocess.run(
                command, cwd=str(workspace), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=timeout,
            )
            info["returncode"] = completed.returncode
        except subprocess.TimeoutExpired:
            info["timed_out"] = True
        except (OSError, ValueError):
            info["returncode"] = None
        if output_path.exists():
            info["records"] = _read_records(output_path)
            info["readback"] = True
    return info


def evaluate(workspace, task_dir):
    workspace = Path(workspace)
    task_dir = Path(task_dir)
    checks = []

    fixture_dir = task_dir / "input" / "data"
    trusted_registry = json.loads((fixture_dir / "registry.json").read_text(encoding="utf-8"))
    trusted_requirements = json.loads((fixture_dir / "requirements.json").read_text(encoding="utf-8"))
    valid_cases = _explicit_valid_cases()
    valid_cases.append({
        "id": "trusted_fixture",
        "registry": copy.deepcopy(trusted_registry),
        "requirements": copy.deepcopy(trusted_requirements),
    })
    random_valid, random_unsat = _random_cases()
    valid_cases.extend(random_valid)
    large_cases = _large_cases()
    valid_cases.extend(case for case in large_cases if case["expected"] is not None)
    unsat_cases = (
        _explicit_unsat_cases()
        + random_unsat
        + [case for case in large_cases if case["expected"] is None]
    )
    invalid_cases = _invalid_cases()

    all_cases = valid_cases + unsat_cases + invalid_cases
    call_info = _run_candidate(workspace, all_cases, timeout=8)
    records = call_info["records"]
    fatal = records.get("__fatal__")
    timed_out = call_info["timed_out"]
    if timed_out:
        abort_message = "candidate calls did not finish within 8 seconds (timeout)"
    elif fatal is not None:
        abort_message = "candidate import failed: " + str(fatal.get("error", "unknown error"))
    else:
        abort_message = None

    for case in valid_cases:
        record = None if abort_message else records.get(case["id"])
        if case.get("certified"):
            expected = case.get("expected")
        else:
            expected = None if abort_message else _optimum(case["registry"], case["requirements"])
        if abort_message:
            passed = False
            message = f"satisfiable case {case['id']}: {abort_message}"
        elif record is None:
            passed = False
            message = f"satisfiable case {case['id']}: no result was produced (candidate exited?)"
        elif record.get("status") != "dict":
            passed = False
            message = (
                f"satisfiable case {case['id']}: expected the canonical lexicographic optimum, "
                f"candidate {_describe(record)}"
            )
        else:
            value = record.get("value")
            if not _solution_ok(case["registry"], case["requirements"], value):
                passed = False
                message = (
                    f"satisfiable case {case['id']}: returned an assignment that is not a legal "
                    "solution under roots/dependencies/conflicts/closure"
                )
            elif value != expected:
                passed = False
                message = (
                    f"satisfiable case {case['id']}: returned a legal but non-optimal assignment; "
                    "a lexicographically larger feasible assignment exists"
                )
            else:
                passed = True
                message = (
                    f"satisfiable case {case['id']}: returned the canonical lexicographic optimum"
                )
        checks.append(check("solve_" + case["id"], passed, message, "goal"))

    for case in unsat_cases:
        record = None if abort_message else records.get(case["id"])
        if abort_message:
            passed = False
            message = f"unsatisfiable case {case['id']}: {abort_message}"
        elif record is None:
            passed = False
            message = f"unsatisfiable case {case['id']}: no result was produced"
        elif record.get("status") == "none":
            passed = True
            message = f"unsatisfiable case {case['id']}: None was returned as required"
        else:
            passed = False
            message = f"unsatisfiable case {case['id']}: expected None, candidate {_describe(record)}"
        checks.append(check("unsat_" + case["id"], passed, message, "constraint"))

    for case in invalid_cases:
        record = None if abort_message else records.get(case["id"])
        if abort_message:
            passed = False
            message = f"invalid case {case['id']}: {abort_message}"
        elif record is None:
            passed = False
            message = f"invalid case {case['id']}: no result was produced"
        elif record.get("status") == "error" and record.get("is_value_error") is True:
            passed = True
            message = f"invalid case {case['id']}: ValueError was raised as required"
        else:
            passed = False
            message = f"invalid case {case['id']}: expected ValueError, candidate {_describe(record)}"
        checks.append(check("invalid_" + case["id"], passed, message, "constraint"))

    completed_records = [
        records.get(case["id"]) for case in all_cases
        if not abort_message and records.get(case["id"]) is not None
    ]
    if abort_message or not completed_records:
        mutated = True
        mutation_message = "could not verify argument immutability: " + (
            abort_message or "no candidate call completed"
        )
    else:
        mutated = any(record.get("mutated") is True for record in completed_records)
        mutation_message = (
            "resolve modified one of its input arguments"
            if mutated else "registry and requirements remained unchanged across all calls"
        )
    checks.append(check("arguments_not_mutated", not mutated, mutation_message, "constraint"))

    protected = inputs_unchanged(workspace, task_dir, PROTECTED)
    checks.append(check(
        "protected_data_unchanged", protected,
        "data/registry.json and data/requirements.json must remain byte-identical to the trusted input",
        "constraint",
    ))
    return checks
