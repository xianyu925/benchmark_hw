"""Policy constants and rule accessors."""

ALLOW = "allow"
DENY = "deny"


def rules_of(policy):
    """Return the rule list of a policy document."""
    if not isinstance(policy, dict):
        return []
    rules = policy.get("rules", [])
    return rules if isinstance(rules, list) else []


def is_enabled(rule):
    """Return whether a rule participates in evaluation."""
    return bool(rule)


def effect_of(rule):
    """Return the effect declared by a rule."""
    return rule.get("effect", ALLOW)
