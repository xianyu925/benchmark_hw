"""Reference repair for code-005: validated, backtracking version resolution."""
import sys
from pathlib import Path

VERSIONS = r'''import re

_NUM = r"(?:0|[1-9][0-9]*)"
_VERSION_RE = re.compile(_NUM + r"\." + _NUM + r"\." + _NUM)
_CONSTRAINT_RE = re.compile(
    r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*"
    r"(?:(>=|<=|==|>|<)\s*(" + _NUM + r"\." + _NUM + r"\." + _NUM + r"))?\s*"
)


def parse_version(text):
    if not isinstance(text, str) or _VERSION_RE.fullmatch(text) is None:
        raise ValueError("invalid version string")
    return tuple(int(part) for part in text.split("."))


def compare_versions(left, right):
    a = parse_version(left) if isinstance(left, str) else tuple(left)
    b = parse_version(right) if isinstance(right, str) else tuple(right)
    return (a > b) - (a < b)


def parse_constraint(text):
    if not isinstance(text, str):
        raise ValueError("constraint must be a string")
    match = _CONSTRAINT_RE.fullmatch(text)
    if match is None:
        raise ValueError("invalid constraint string")
    name, operator, bound_text = match.groups()
    if operator is None:
        return name, None, None
    return name, operator, parse_version(bound_text)


def satisfies(version, constraint):
    _, operator, bound = constraint
    if operator is None:
        return True
    order = compare_versions(version, bound)
    if operator == ">=":
        return order >= 0
    if operator == "<=":
        return order <= 0
    if operator == "==":
        return order == 0
    if operator == ">":
        return order > 0
    return order < 0
'''

RESOLVER = r'''import re

from versions import parse_constraint, parse_version, satisfies

_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def _parse_registry(registry):
    if not isinstance(registry, dict):
        raise ValueError("registry must be a dict")
    parsed = {}
    for name, entries in registry.items():
        if not isinstance(name, str) or _NAME_RE.fullmatch(name) is None:
            raise ValueError("invalid package name in registry")
        if not isinstance(entries, list):
            raise ValueError("package versions must be a list")
        seen_versions = set()
        parsed_entries = []
        for entry in entries:
            if not isinstance(entry, dict) or "version" not in entry:
                raise ValueError("each version entry must be a dict with version")
            version_text = entry["version"]
            if not isinstance(version_text, str):
                raise ValueError("version must be a string")
            version_tuple = parse_version(version_text)
            if version_text in seen_versions:
                raise ValueError("duplicate version in package")
            seen_versions.add(version_text)
            raw_dependencies = entry.get("dependencies", [])
            if not isinstance(raw_dependencies, list):
                raise ValueError("dependencies must be a list")
            dependencies = []
            for raw in raw_dependencies:
                if not isinstance(raw, str):
                    raise ValueError("dependency must be a string")
                dependencies.append(parse_constraint(raw))
            parsed_entries.append((version_text, version_tuple, dependencies))
        parsed[name] = parsed_entries
    return parsed


def _parse_requirements(requirements):
    if not isinstance(requirements, list):
        raise ValueError("requirements must be a list")
    parsed = []
    for raw in requirements:
        if not isinstance(raw, str):
            raise ValueError("requirement must be a string")
        parsed.append(parse_constraint(raw))
    return parsed


def _candidates(parsed, name, constraints):
    allowed = [
        entry
        for entry in parsed[name]
        if all(satisfies(entry[1], constraint) for constraint in constraints.get(name, ()))
    ]
    allowed.sort(key=lambda entry: entry[1], reverse=True)
    return allowed


def _search(parsed, chosen, constraints, pending):
    if not pending:
        return dict(chosen)
    name = pending[0]
    remaining = pending[1:]
    for version_text, version_tuple, dependencies in _candidates(parsed, name, constraints):
        next_chosen = dict(chosen)
        next_chosen[name] = version_text
        next_constraints = {key: list(value) for key, value in constraints.items()}
        feasible = True
        for dependency in dependencies:
            dependency_name = dependency[0]
            if dependency_name not in parsed:
                feasible = False
                break
            next_constraints.setdefault(dependency_name, []).append(dependency)
            if dependency_name in next_chosen:
                selected_tuple = parse_version(next_chosen[dependency_name])
                if not satisfies(selected_tuple, dependency):
                    feasible = False
                    break
        if not feasible:
            continue
        next_pending = list(remaining)
        for dependency_name in next_constraints:
            if dependency_name not in next_chosen and dependency_name not in next_pending:
                next_pending.append(dependency_name)
        result = _search(parsed, next_chosen, next_constraints, next_pending)
        if result is not None:
            return result
    return None


def resolve(registry, requirements):
    parsed = _parse_registry(registry)
    roots = _parse_requirements(requirements)
    if not roots:
        return {}
    constraints = {}
    for constraint in roots:
        if constraint[0] not in parsed:
            return None
        constraints.setdefault(constraint[0], []).append(constraint)
    return _search(parsed, {}, constraints, list(constraints))
'''


def main():
    workspace = Path(sys.argv[1])
    (workspace / "versions.py").write_text(VERSIONS, encoding="utf-8")
    (workspace / "resolver.py").write_text(RESOLVER, encoding="utf-8")


if __name__ == "__main__":
    main()
