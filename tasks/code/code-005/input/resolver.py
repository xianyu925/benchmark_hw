"""Prototype dependency resolver.

The prototype walks the requirements in a queue, chooses the
lexicographically largest matching version, and never revisits a package.
"""
from versions import parse_constraint, satisfies


def resolve(registry, requirements):
    selected = {}
    queue = [parse_constraint(text) for text in requirements]
    while queue:
        constraint = queue.pop(0)
        name = constraint[0]
        if name in selected:
            if not satisfies(selected[name], constraint):
                return None
            continue
        candidates = [
            entry
            for entry in registry.get(name, [])
            if satisfies(entry["version"], constraint)
        ]
        if not candidates:
            return None
        chosen = max(candidates, key=lambda entry: entry["version"])
        selected[name] = chosen["version"]
        for dependency in chosen.get("dependencies", []):
            queue.append(parse_constraint(dependency))
    return selected
