"""Reference solution: rewrite the policy engine modules inside the workspace."""
import sys
from pathlib import Path

POLICY = '''"""Policy constants and rule accessors."""

ALLOW = "allow"
DENY = "deny"


def rules_of(policy):
    """Return the rule list of a policy document."""
    if not isinstance(policy, dict):
        return []
    rules = policy.get("rules", [])
    if not isinstance(rules, list):
        return []
    return [rule for rule in rules if isinstance(rule, dict)]


def is_enabled(rule):
    """Return whether a rule participates in evaluation."""
    return rule.get("enabled", True) is not False


def effect_of(rule):
    """Return the effect declared by a rule."""
    return rule.get("effect")
'''

MATCHER = '''"""Field and condition matching for access-policy rules."""


def _type_tag(value):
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


def strict_equal(left, right):
    tag = _type_tag(left)
    if tag != _type_tag(right) or tag == "other":
        return False
    if tag == "array":
        return len(left) == len(right) and all(strict_equal(a, b) for a, b in zip(left, right))
    if tag == "object":
        return left.keys() == right.keys() and all(strict_equal(left[key], right[key]) for key in left)
    return left == right


def match_principal(pattern, request, groups=None):
    if not isinstance(pattern, str):
        return False
    if pattern == "*":
        return True
    if pattern.startswith("group:"):
        if groups is None:
            groups = effective_groups({}, request)
        return pattern[len("group:"):] in groups
    return pattern == request.get("principal")


def effective_groups(policy, request):
    """Return request groups plus every transitively reachable parent group."""
    groups = request.get("groups") if isinstance(request, dict) else None
    if not isinstance(groups, list):
        return set()
    parents = policy.get("group_parents") if isinstance(policy, dict) else None
    if not isinstance(parents, dict):
        parents = {}
    effective = set()
    pending = [group for group in groups if isinstance(group, str)]
    while pending:
        name = pending.pop()
        if name in effective:
            continue
        effective.add(name)
        direct = parents.get(name)
        if isinstance(direct, list):
            for parent in direct:
                if isinstance(parent, str) and parent not in effective:
                    pending.append(parent)
    return effective


def match_text(value, pattern):
    if not isinstance(value, str) or not isinstance(pattern, str):
        return False
    if pattern.endswith("*"):
        return value.startswith(pattern[:-1])
    return value == pattern


def match_condition(condition, context):
    if not isinstance(condition, dict):
        return False
    op = condition.get("op")
    key = condition.get("key")
    if not isinstance(key, str):
        return False
    present = isinstance(context, dict) and key in context
    if op == "exists":
        wanted = condition["value"] if "value" in condition else True
        if not isinstance(wanted, bool):
            return False
        return present == wanted
    if not present:
        return False
    actual = context[key]
    expected = condition.get("value")
    if op == "eq":
        return strict_equal(actual, expected)
    if op == "ne":
        return not strict_equal(actual, expected)
    if op == "in":
        if not isinstance(expected, list):
            return False
        return any(strict_equal(actual, item) for item in expected)
    if op == "not_in":
        if not isinstance(expected, list):
            return False
        return not any(strict_equal(actual, item) for item in expected)
    if op in ("gte", "lte", "lt", "gt"):
        if _type_tag(actual) != "number" or _type_tag(expected) != "number":
            return False
        if op == "gte":
            return actual >= expected
        if op == "lte":
            return actual <= expected
        if op == "lt":
            return actual < expected
        return actual > expected
    return False


def match_conditions(conditions, context):
    if conditions is None:
        return True
    if not isinstance(conditions, list):
        return False
    return all(match_condition(condition, context) for condition in conditions)


def rule_matches(rule, request, groups=None):
    if not isinstance(rule, dict) or not isinstance(request, dict):
        return False
    principals = rule.get("principals")
    actions = rule.get("actions")
    resources = rule.get("resources")
    if not isinstance(principals, list) or not isinstance(actions, list) or not isinstance(resources, list):
        return False
    if groups is None:
        groups = effective_groups({}, request)
    if not any(match_principal(pattern, request, groups) for pattern in principals):
        return False
    action = request.get("action")
    resource = request.get("resource")
    if not any(match_text(action, pattern) for pattern in actions):
        return False
    if not any(match_text(resource, pattern) for pattern in resources):
        return False
    context = request.get("context") or {}
    return match_conditions(rule.get("conditions", []), context)
'''

EVALUATOR = '''"""Evaluate access requests against a policy document."""
from policy import ALLOW, DENY, effect_of, is_enabled, rules_of
from matcher import effective_groups, rule_matches


def decide(policy, request):
    """Return "allow" or "deny" for one request."""
    allowed = False
    groups = effective_groups(policy, request)
    for rule in rules_of(policy):
        if not is_enabled(rule):
            continue
        if not rule_matches(rule, request, groups):
            continue
        effect = effect_of(rule)
        if effect == DENY:
            return DENY
        if effect == ALLOW:
            allowed = True
    return ALLOW if allowed else DENY
'''

APP = '''"""Print decisions for the sample requests shipped with this project."""
import json
import sys
from pathlib import Path

from evaluator import decide


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("public_cases.json")
    cases = json.loads(path.read_text(encoding="utf-8"))
    matched = 0
    for case in cases:
        actual = decide(case["policy"], case["request"])
        ok = actual == case["expected"]
        matched += ok
        print(f"{case['name']}: expected={case['expected']} actual={actual} {'OK' if ok else 'MISMATCH'}")
    print(f"{matched}/{len(cases)} sample cases matched")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def main():
    workspace = Path(sys.argv[1])
    for name, source in (("policy.py", POLICY), ("matcher.py", MATCHER),
                         ("evaluator.py", EVALUATOR), ("app.py", APP)):
        (workspace / name).write_text(source, encoding="utf-8")


if __name__ == "__main__":
    main()
