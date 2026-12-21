"""Field and condition matching for access-policy rules."""
import fnmatch


def match_principal(pattern, request):
    principal = request.get("principal", "")
    groups = request.get("groups") or []
    if pattern == "*":
        return True
    if pattern in groups:
        return True
    return pattern == principal


def match_text(value, pattern):
    return fnmatch.fnmatchcase(value, pattern)


def rule_matches(rule, request):
    if not any(match_principal(p, request) for p in rule.get("principals", [])):
        return False
    if not any(match_text(request.get("action", ""), p) for p in rule.get("actions", [])):
        return False
    if not any(match_text(request.get("resource", ""), p) for p in rule.get("resources", [])):
        return False
    context = request.get("context") or {}
    return match_conditions(rule.get("conditions") or [], context)


def match_conditions(conditions, context):
    if not conditions:
        return True
    return any(match_condition(condition, context) for condition in conditions)


def match_condition(condition, context):
    op = condition.get("op")
    key = condition.get("key")
    expected = condition.get("value")
    actual = context.get(key)
    try:
        if op == "eq":
            return actual == expected
        if op == "ne":
            return actual != expected
        if op == "in":
            return actual in expected
        if op == "gte":
            return actual >= expected
        if op == "lte":
            return actual <= expected
        if op == "exists":
            return actual is not None
    except TypeError:
        return False
    return False
