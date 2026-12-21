"""Trusted property-based verifier for the transitive dependency resolver."""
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
_VERSION_RE = re.compile(_NUM + r"\." + _NUM + r"\." + _NUM)
_CONSTRAINT_RE = re.compile(
    r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*"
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
    result = []
    for entry in entries:
        if isinstance(entry, str):
            result.append({"version": entry})
        else:
            result.append({"version": entry[0], "dependencies": list(entry[1])})
    return result


def _parse_version(text):
    if not isinstance(text, str) or _VERSION_RE.fullmatch(text) is None:
        raise ValueError("bad version")
    return tuple(int(part) for part in text.split("."))


def _parse_constraint(text):
    if not isinstance(text, str):
        raise ValueError("bad constraint")
    match = _CONSTRAINT_RE.fullmatch(text)
    if match is None:
        raise ValueError("bad constraint")
    name, operator, bound = match.groups()
    return name, operator, (None if operator is None else _parse_version(bound))


def _matches(version_tuple, constraint):
    _, operator, bound = constraint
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


def _solution_ok(registry, requirements, solution):
    """Accept any assignment satisfying roots, dependencies, and exact closure."""
    if not isinstance(solution, dict):
        return False
    versions = _version_map(registry)
    for name, selected in solution.items():
        if not isinstance(name, str) or not isinstance(selected, str):
            return False
        if name not in versions or selected not in versions[name]:
            return False
    roots = [_parse_constraint(text) for text in requirements]
    for constraint in roots:
        name = constraint[0]
        if name not in solution or name not in versions:
            return False
        if not _matches(_parse_version(solution[name]), constraint):
            return False
    reachable = set()
    stack = [constraint[0] for constraint in roots]
    while stack:
        name = stack.pop()
        if name in reachable:
            continue
        if name not in solution or name not in versions or solution[name] not in versions[name]:
            return False
        reachable.add(name)
        for dependency_text in versions[name][solution[name]].get("dependencies", []):
            dependency = _parse_constraint(dependency_text)
            dependency_name = dependency[0]
            if dependency_name not in solution or dependency_name not in versions:
                return False
            if not _matches(_parse_version(solution[dependency_name]), dependency):
                return False
            if dependency_name not in reachable:
                stack.append(dependency_name)
    return set(solution) == reachable


def _exists(registry, requirements):
    """Independent finite-domain oracle: enumerate every package choice plus unselected."""
    names = sorted(registry)
    roots = [_parse_constraint(text) for text in requirements]
    version_maps = _version_map(registry)
    choices = [[None] + list(version_maps[name]) for name in names]
    for combination in itertools.product(*choices):
        assignment = {
            name: selected for name, selected in zip(names, combination)
            if selected is not None
        }
        valid = True
        for constraint in roots:
            name = constraint[0]
            if name not in assignment:
                valid = False
                break
            if not _matches(_parse_version(assignment[name]), constraint):
                valid = False
                break
        if not valid:
            continue
        for name, selected in assignment.items():
            for dependency_text in version_maps[name][selected].get("dependencies", []):
                dependency = _parse_constraint(dependency_text)
                target = dependency[0]
                if target not in assignment:
                    valid = False
                    break
                if not _matches(_parse_version(assignment[target]), dependency):
                    valid = False
                    break
            if not valid:
                break
        if valid:
            return True
    return False


def _explicit_valid_cases():
    return [
        {"id": "empty_problem", "registry": {}, "requirements": []},
        {
            "id": "numeric_version_ordering",
            "registry": {"alpha": _pkg("1.2.0", "1.10.0")},
            "requirements": ["alpha>1.2.0"],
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
        },
        {
            "id": "diamond_shared",
            "registry": {
                "a": _pkg(("1.0.0", ["shared>=1.0.0", "shared<2.0.0"])),
                "b": _pkg(("1.0.0", ["shared>=1.5.0"])),
                "shared": _pkg("2.0.0", "1.5.0", "1.0.0"),
            },
            "requirements": ["a", "b"],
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
    ]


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
        {
            "id": "bad_requirement_name",
            "registry": valid_registry,
            "requirements": ["-p"],
        },
        {
            "id": "version_entry_not_dict",
            "registry": {"p": ["1.0.0"]},
            "requirements": [],
        },
        {"id": "registry_package_not_list", "registry": {"p": {"version": "1.0.0"}}, "requirements": []},
        {"id": "unselected_invalid_entry", "registry": {"p": _pkg("1.0.0"), "q": _pkg("0.1")}, "requirements": ["p"]},
    ]


def _random_cases(seed=5005, sat_target=6, unsat_target=6):
    rng = random.Random(seed)
    pool = ["1.0.0", "1.2.0", "1.10.0", "2.0.0"]
    names = ["p0", "p1", "p2", "p3"]

    def make_registry():
        registry = {}
        for name in names:
            versions = rng.sample(pool, rng.randint(1, 3))
            entries = []
            for version in versions:
                dependencies = []
                for _ in range(rng.randint(0, 2)):
                    target = rng.choice(names)
                    operator = rng.choice([None, ">=", ">", "<=", "<", "=="])
                    bound = rng.choice(pool)
                    dependencies.append(target if operator is None else target + operator + bound)
                entries.append({"version": version, "dependencies": dependencies})
            registry[name] = entries
        roots = []
        for _ in range(rng.randint(1, 3)):
            target = rng.choice(names)
            operator = rng.choice([None, ">=", ">", "<=", "<", "=="])
            bound = rng.choice(pool)
            roots.append(target if operator is None else target + operator + bound)
        return registry, roots

    satisfied, unsatisfied = [], []
    attempts = 0
    while (len(satisfied) < sat_target or len(unsatisfied) < unsat_target) and attempts < 2000:
        attempts += 1
        registry, roots = make_registry()
        if len(unsatisfied) < unsat_target and rng.random() < 0.35:
            roots = roots + ["p0>=2.0.0", "p0<2.0.0"]
        if _exists(registry, roots):
            if len(satisfied) < sat_target:
                satisfied.append({"registry": registry, "requirements": roots})
        else:
            if len(unsatisfied) < unsat_target:
                unsatisfied.append({"registry": registry, "requirements": roots})
    fallback = {
        "registry": {"p0": _pkg("1.0.0", "1.10.0"), "p1": _pkg("2.0.0")},
        "requirements": ["p0>=1.0.0", "p1"],
    }
    while len(satisfied) < sat_target:
        satisfied.append(copy.deepcopy(fallback))
    while len(unsatisfied) < unsat_target:
        unsatisfied.append({
            "registry": copy.deepcopy(fallback["registry"]),
            "requirements": ["p0>=2.0.0", "p0<2.0.0"],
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
        return "returned a dict that fails the solution invariants"
    if status == "bad_type":
        return "returned a value of type " + str(record.get("type_name", "unknown"))
    return "produced an unexpected result record"


def _run_candidate(workspace, cases, timeout=8):
    info = {"timed_out": False, "returncode": None, "records": {}, "readback": False}
    with tempfile.TemporaryDirectory(prefix="verifyflow-code005-", ignore_cleanup_errors=True) as tmp:
        temporary = Path(tmp)
        cases_path = temporary / "cases.json"
        output_path = temporary / "candidate.jsonl"
        runner_path = temporary / "runner.py"
        cases_path.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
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
    unsat_cases = _explicit_unsat_cases() + random_unsat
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
        if abort_message:
            passed = False
            message = f"satisfiable case {case['id']}: {abort_message}"
        elif record is None:
            passed = False
            message = f"satisfiable case {case['id']}: no result was produced (candidate exited?)"
        elif record.get("status") == "dict" and _solution_ok(
                case["registry"], case["requirements"], record.get("value")):
            passed = True
            message = f"satisfiable case {case['id']}: a valid complete assignment was accepted"
        else:
            passed = False
            message = f"satisfiable case {case['id']}: expected a valid assignment, candidate {_describe(record)}"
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
