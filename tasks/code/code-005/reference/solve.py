"""Reference repair for code-005.

The resolver validates the whole input (including every version's conflicts),
then computes the unique canonical optimum by deciding package values in
sorted package-name order.  Each decision asks a feasibility oracle whether a
completion exists; the oracle only ever grows the selected set from the roots
through declared dependencies, so closure and reachability are maintained by
construction.  Conflicts are propagated as forbidden constraints.

The lexicographic search is not simply "pick the highest version of each
required package": a later package's lower version may be needed to keep an
earlier package's higher version, or to make an earlier package reachable at
all.  The per-position feasibility calls handle both cases.
"""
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
            raw_conflicts = entry.get("conflicts", [])
            if not isinstance(raw_conflicts, list):
                raise ValueError("conflicts must be a list")
            conflicts = []
            seen_conflicts = set()
            for raw in raw_conflicts:
                if not isinstance(raw, str):
                    raise ValueError("conflict must be a string")
                conflict = parse_constraint(raw)
                if conflict in seen_conflicts:
                    raise ValueError("duplicate conflict constraint")
                seen_conflicts.add(conflict)
                conflicts.append(conflict)
            parsed_entries.append((version_text, version_tuple, dependencies, conflicts))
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


class _Search:
    """Canonical lexicographic optimizer with a forward feasibility oracle."""

    def __init__(self, parsed, roots):
        self.parsed = parsed
        self.roots = roots
        self.names = sorted(parsed)
        self.root_names = {constraint[0] for constraint in roots}
        self.root_constraints = {}
        for constraint in roots:
            self.root_constraints.setdefault(constraint[0], []).append(constraint)

    def _conflicts_ok(self, name, entry, assigned):
        """Conflicts declared by entry must not match any selected version."""
        for conflict in entry[3]:
            if conflict[0] == name:
                if satisfies(entry[1], conflict):
                    return False
            else:
                target = assigned.get(conflict[0])
                if target is not None and satisfies(target[1], conflict):
                    return False
        return True

    def _feasible(self, prefix):
        """Return True iff prefix (dict name -> version string or None) extends."""
        fixed_missing = {name for name, value in prefix.items() if value is None}
        fixed_present = {name: value for name, value in prefix.items() if value is not None}
        parsed = self.parsed
        roots = self.roots
        failed = set()

        def search(assigned):
            state = tuple(sorted((name, entry[0]) for name, entry in assigned.items()))
            if state in failed:
                return False
            required = set(self.root_names)
            constraints = {
                name: list(values) for name, values in self.root_constraints.items()
            }
            forbidden = {}
            for entry in assigned.values():
                for dependency in entry[2]:
                    required.add(dependency[0])
                    constraints.setdefault(dependency[0], []).append(dependency)
                for conflict in entry[3]:
                    forbidden.setdefault(conflict[0], []).append(conflict)
            pending = [name for name in required if name not in assigned]
            if any(name in fixed_missing for name in pending):
                failed.add(state)
                return False
            if not pending:
                if all(name in assigned for name in fixed_present):
                    return True
                failed.add(state)
                return False

            # Minimum-remaining-values choice keeps the backtracking small.
            best_name = None
            best_candidates = None
            for name in pending:
                candidates = []
                for entry in parsed.get(name, ()):
                    if name in fixed_present and entry[0] != fixed_present[name]:
                        continue
                    if not all(
                            satisfies(entry[1], constraint)
                            for constraint in constraints.get(name, ())):
                        continue
                    if any(
                            satisfies(entry[1], conflict)
                            for conflict in forbidden.get(name, ())):
                        continue
                    if not self._conflicts_ok(name, entry, assigned):
                        continue
                    candidates.append(entry)
                if not candidates:
                    failed.add(state)
                    return False
                if best_candidates is None or len(candidates) < len(best_candidates):
                    best_name, best_candidates = name, candidates

            for entry in best_candidates:
                feasible = True
                for dependency in entry[2]:
                    target = dependency[0]
                    if target == best_name:
                        if not satisfies(entry[1], dependency):
                            feasible = False
                            break
                    elif target in assigned:
                        if not satisfies(assigned[target][1], dependency):
                            feasible = False
                            break
                if not feasible:
                    continue
                next_assigned = dict(assigned)
                next_assigned[best_name] = entry
                if search(next_assigned):
                    return True
            failed.add(state)
            return False

        return search({})

    def solve(self):
        if not self.roots:
            return {}
        if any(name not in self.parsed for name in self.root_names):
            return None
        fixed = {}
        for name in self.names:
            entries = sorted(self.parsed[name], key=lambda entry: entry[1], reverse=True)
            chosen = False
            for entry in entries:
                prefix = dict(fixed)
                prefix[name] = entry[0]
                if self._feasible(prefix):
                    fixed[name] = entry[0]
                    chosen = True
                    break
            if not chosen:
                prefix = dict(fixed)
                prefix[name] = None
                if not self._feasible(prefix):
                    return None
                fixed[name] = None
        return {name: value for name, value in fixed.items() if value is not None}


def resolve(registry, requirements):
    parsed = _parse_registry(registry)
    roots = _parse_requirements(requirements)
    if not roots:
        return {}
    return _Search(parsed, roots).solve()
'''


def main():
    workspace = Path(sys.argv[1])
    (workspace / "versions.py").write_text(VERSIONS, encoding="utf-8")
    (workspace / "resolver.py").write_text(RESOLVER, encoding="utf-8")


if __name__ == "__main__":
    main()
