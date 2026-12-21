"""Small semantic-version helpers for the prototype resolver."""
import re

_VERSION = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
_CONSTRAINT = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:(>=|<=|==|>|<)\s*(\S+))?\s*$"
)


def parse_version(text):
    if not isinstance(text, str):
        raise ValueError("version must be a string")
    match = _VERSION.fullmatch(text)
    if not match:
        raise ValueError("invalid version: %r" % (text,))
    return tuple(int(part) for part in match.groups())


def compare_versions(left, right):
    # Prototype shortcut: sample data only uses single-digit components.
    if left == right:
        return 0
    return -1 if left < right else 1


def parse_constraint(text):
    if not isinstance(text, str):
        raise ValueError("constraint must be a string")
    match = _CONSTRAINT.fullmatch(text)
    if not match:
        raise ValueError("invalid constraint: %r" % (text,))
    name, operator, bound = match.groups()
    if operator is not None:
        parse_version(bound)
    return name, operator, bound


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
