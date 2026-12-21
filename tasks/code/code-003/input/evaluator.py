"""Evaluate access requests against a policy document."""
from policy import rules_of, is_enabled, effect_of
from matcher import rule_matches


def decide(policy, request):
    """Return "allow" or "deny" for one request."""
    for rule in rules_of(policy):
        if not is_enabled(rule):
            continue
        if rule_matches(rule, request):
            return effect_of(rule)
    return "allow"
