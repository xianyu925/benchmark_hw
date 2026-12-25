"""Reference repair for code-005.

The resolver validates the whole input (version entries, dependencies, conflict
constraints and per-version features), then computes the unique canonical
optimum by deciding package versions in sorted package-name order.  A
feasibility oracle answers whether a prefix assignment can be completed.

Feasibility is a forward search from the roots: the selected set only grows
through dependencies of selected versions, so exact reachability closure holds
by construction.  Every root/dependency constraint can request package
features.  Requested features are accumulated monotonically and their declared
dependency lists become active; self requests and feature cycles therefore
reach a finite least fixed point.  Conflicts remain feature-free negative
constraints checked in both directions.
"""
import sys
from pathlib import Path

VERSIONS = r'''import re

_NUM = r"(?:0|[1-9][0-9]*)"
_FEATURE_NAME = r"[a-z][a-z0-9-]*"
FEATURE_NAME_RE = re.compile(_FEATURE_NAME)
_FEATURE_LIST = (
    r"\[\s*(" + _FEATURE_NAME + r"(?:\s*,\s*" + _FEATURE_NAME + r")*)\s*\]"
)
_VERSION_RE = re.compile(_NUM + r"\." + _NUM + r"\." + _NUM)
_CONSTRAINT_RE = re.compile(
    r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*"
    r"(?:" + _FEATURE_LIST + r")?\s*"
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


def parse_constraint(text, allow_features=True):
    if not isinstance(text, str):
        raise ValueError("constraint must be a string")
    match = _CONSTRAINT_RE.fullmatch(text)
    if match is None:
        raise ValueError("invalid constraint string")
    name, feature_text, operator, bound_text = match.groups()
    if feature_text is None:
        features = frozenset()
    else:
        if not allow_features:
            raise ValueError("feature requests are not allowed in conflict constraints")
        pieces = [piece.strip() for piece in feature_text.split(",")]
        if not pieces or any(FEATURE_NAME_RE.fullmatch(piece) is None for piece in pieces):
            raise ValueError("invalid feature name")
        features = frozenset(pieces)
    if operator is None:
        return name, None, None, features
    return name, operator, parse_version(bound_text), features


def satisfies(version, constraint):
    _, operator, bound, _ = constraint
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

from versions import FEATURE_NAME_RE, parse_constraint, parse_version, satisfies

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
                conflict = parse_constraint(raw, allow_features=False)
                if conflict in seen_conflicts:
                    raise ValueError("duplicate conflict constraint")
                seen_conflicts.add(conflict)
                conflicts.append(conflict)
            raw_features = entry.get("features", {})
            if not isinstance(raw_features, dict):
                raise ValueError("features must be a dict")
            features = {}
            for feature_name, raw_constraints in raw_features.items():
                if (not isinstance(feature_name, str)
                        or FEATURE_NAME_RE.fullmatch(feature_name) is None):
                    raise ValueError("invalid feature name")
                if not isinstance(raw_constraints, list):
                    raise ValueError("feature dependencies must be a list")
                parsed_constraints = []
                for raw in raw_constraints:
                    if not isinstance(raw, str):
                        raise ValueError("feature dependency must be a string")
                    parsed_constraints.append(parse_constraint(raw))
                features[feature_name] = tuple(parsed_constraints)
            raw_alternatives = entry.get("alternatives", [])
            if not isinstance(raw_alternatives, list):
                raise ValueError("alternatives must be a list")
            alternatives = []
            for group in raw_alternatives:
                if not isinstance(group, list) or not group:
                    raise ValueError("each alternative group must be a non-empty list")
                parsed_group = []
                for raw in group:
                    if not isinstance(raw, str):
                        raise ValueError("alternative option must be a string")
                    parsed_group.append(parse_constraint(raw))
                alternatives.append(tuple(parsed_group))
            alternatives = tuple(alternatives)
            parsed_entries.append(
                (version_text, version_tuple, dependencies, conflicts, features, alternatives)
            )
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

    def _option_eligible(self, assigned, option):
        target = assigned.get(option[0])
        if target is None:
            return False
        if not satisfies(target[1], option):
            return False
        for feature in option[3]:
            if feature not in target[4]:
                return False
        return True

    def _closure(self, assigned):
        """Compute active features and satisfied OR options for assigned versions.

        Returns (required, constraints, requests, forbidden, unsatisfied) or
        None when an assigned version lacks a requested feature or violates a
        constraint.  Every satisfied option contributes its target and feature
        requests like an active dependency.  All satisfied options (not only
        one per group) are counted, matching the specification.
        """
        required = set(self.root_names)
        constraints = {name: list(values) for name, values in self.root_constraints.items()}
        requests = {}
        for name, values in self.root_constraints.items():
            for constraint in values:
                if constraint[3]:
                    requests.setdefault(name, set()).update(constraint[3])
        forbidden = {}
        for entry in assigned.values():
            for dependency in entry[2]:
                required.add(dependency[0])
                constraints.setdefault(dependency[0], []).append(dependency)
                if dependency[3]:
                    requests.setdefault(dependency[0], set()).update(dependency[3])
            for conflict in entry[3]:
                forbidden.setdefault(conflict[0], []).append(conflict)

        satisfied_groups = set()
        satisfied_targets = {}
        for name in sorted(assigned):
            entry = assigned[name]
            for group_index, group in enumerate(entry[5]):
                for option in group:
                    if self._option_eligible(assigned, option):
                        satisfied_groups.add((name, group_index))
                        satisfied_targets.setdefault(name, []).append(option[0])
                        required.add(option[0])
                        constraints.setdefault(option[0], []).append(option)
                        if option[3]:
                            requests.setdefault(option[0], set()).update(option[3])

        processed = {name: set() for name in assigned}
        queue = []
        for name in assigned:
            entry = assigned[name]
            wanted = requests.get(name, set())
            for feature in wanted:
                if feature not in entry[4]:
                    return None
            for feature in wanted:
                queue.append((name, feature))
        while queue:
            name, feature = queue.pop()
            if feature in processed[name]:
                continue
            processed[name].add(feature)
            entry = assigned[name]
            for dependency in entry[4][feature]:
                required.add(dependency[0])
                constraints.setdefault(dependency[0], []).append(dependency)
                if not dependency[3]:
                    continue
                target = dependency[0]
                before = requests.get(target)
                if before is None:
                    requests[target] = set(dependency[3])
                    new_features = set(dependency[3])
                else:
                    new_features = set(dependency[3]) - before
                    before.update(dependency[3])
                if target in assigned and new_features:
                    target_entry = assigned[target]
                    for added in new_features:
                        if added not in target_entry[4]:
                            return None
                    for added in new_features:
                        queue.append((target, added))
        for name in assigned:
            if requests.get(name, set()) - processed[name]:
                return None
        for target, values in constraints.items():
            entry = assigned.get(target)
            if entry is not None:
                for constraint in values:
                    if not satisfies(entry[1], constraint):
                        return None
        unsatisfied = []
        for name in sorted(assigned):
            entry = assigned[name]
            for group_index in range(len(entry[5])):
                if (name, group_index) not in satisfied_groups:
                    unsatisfied.append((name, group_index))
        return (required, constraints, requests, forbidden, unsatisfied,
                processed, satisfied_targets)

    def _valid(self, assignment):
        """Validate a complete lexicographic candidate (None means unselected)."""
        assigned = {name: entry for name, entry in assignment.items() if entry is not None}
        closure = self._closure(assigned)
        if closure is None:
            return False
        (required, constraints, requests, forbidden, unsatisfied,
         processed, satisfied_targets) = closure
        if unsatisfied:
            return False
        if not required <= set(assigned):
            return False
        for name, entry in assigned.items():
            if not self._conflicts_ok(name, entry, assigned):
                return False
        reachable = set()
        stack = list(self.root_names)
        while stack:
            name = stack.pop()
            if name in reachable:
                continue
            if name not in assigned:
                return False
            reachable.add(name)
            entry = assigned[name]
            for dependency in entry[2]:
                if dependency[0] not in reachable:
                    stack.append(dependency[0])
            for feature in processed[name]:
                for dependency in entry[4][feature]:
                    if dependency[0] not in reachable:
                        stack.append(dependency[0])
            for target in satisfied_targets.get(name, ()):
                if target not in reachable:
                    stack.append(target)
        return reachable == set(assigned)

    def _feasible(self, prefix):
        """Return True iff prefix can be extended to a valid assignment.

        Prefix maps package name -> version string or None (fixed missing).
        Propagation uses only necessary conditions derived from decisions made
        so far: closure of roots/assigned deps/satisfied options, feature
        requests, conflict forbiddance, and OR-group viability.  Branching is
        MRV over package domains; failed decision states are memoized.
        """
        decisions = {}
        for name, value in prefix.items():
            if value is None:
                decisions[name] = None
            else:
                entry = None
                for candidate in self.parsed.get(name, ()):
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
            selected = {
                name: entry for name, entry in decisions.items() if entry is not None
            }
            for name, entry in selected.items():
                if not self._conflicts_ok(name, entry, selected):
                    failed.add(state)
                    return False
            closure = self._closure(selected)
            if closure is None:
                failed.add(state)
                return False
            (required, constraints, requests, forbidden, unsatisfied,
             processed, satisfied_targets) = closure
            if any(name not in self.parsed for name in required):
                failed.add(state)
                return False
            for name, entry in decisions.items():
                if entry is None and name in required:
                    failed.add(state)
                    return False

            domains = {}
            for name in self.names:
                if name in decisions:
                    domains[name] = [decisions[name]]
                    continue
                wanted = requests.get(name, set())
                allowed = []
                for entry in self.parsed[name]:
                    if not all(
                            satisfies(entry[1], constraint)
                            for constraint in constraints.get(name, ())):
                        continue
                    if any(
                            satisfies(entry[1], conflict)
                            for conflict in forbidden.get(name, ())):
                        continue
                    if any(feature not in entry[4] for feature in wanted):
                        continue
                    if not self._conflicts_ok(name, entry, selected):
                        continue
                    allowed.append(entry)
                if name not in required:
                    allowed.append(None)
                if not allowed:
                    failed.add(state)
                    return False
                domains[name] = allowed

            for source, group_index in unsatisfied:
                group = selected[source][5][group_index]
                viable = False
                for option in group:
                    for entry in domains.get(option[0], ()):
                        if entry is None:
                            continue
                        if not satisfies(entry[1], option):
                            continue
                        if any(feature not in entry[4] for feature in option[3]):
                            continue
                        viable = True
                        break
                    if viable:
                        break
                if not viable:
                    failed.add(state)
                    return False

            unassigned = [name for name in self.names if name not in decisions]
            if not unassigned:
                return self._valid({name: entry for name, entry in decisions.items()})
            best_name = min(unassigned, key=lambda name: (len(domains[name]), name))
            values = domains[best_name]
            ordered = sorted(
                (entry for entry in values if entry is not None),
                key=lambda entry: entry[1],
                reverse=True,
            )
            if best_name not in required and None in values:
                ordered = [None] + ordered
            for entry in ordered:
                decisions[best_name] = entry
                if search(decisions):
                    return True
                del decisions[best_name]
            failed.add(state)
            return False

        return search(decisions)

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
