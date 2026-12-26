"""Trusted checker for code-003: import the candidate in an isolated subprocess.

Expected answers come from this file and from task_dir/input, never from the
candidate workspace.  Candidate exceptions, syntax errors, missing modules and
timeouts become ordinary failed checks.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from bench.checks import check, inputs_unchanged

TIMEOUT_SECONDS = 10
PROTECTED = ["public_cases.json"]

RUNNER = r'''
import copy
import json
import sys


def main():
    workspace, cases_path, out_path = sys.argv[1:4]
    with open(cases_path, "r", encoding="utf-8") as handle:
        raw = handle.read()
    sys.path.insert(0, workspace)
    try:
        from evaluator import decide
        import_error = None
    except BaseException as exc:
        decide = None
        import_error = type(exc).__name__ + ": " + str(exc)[:300]
    results = []
    for case in json.loads(raw):
        row = {"id": case["id"]}
        if decide is None:
            row["error"] = import_error
            results.append(row)
            continue
        policy = copy.deepcopy(case["policy"])
        request = copy.deepcopy(case["request"])
        policy_before = copy.deepcopy(policy)
        request_before = copy.deepcopy(request)
        try:
            value = decide(policy, request)
            try:
                shown = value if isinstance(value, str) else repr(value)
            except BaseException:
                shown = "<unrepresentable>"
            row["value"] = shown
            row["is_str"] = type(value) is str
        except BaseException as exc:
            row["error"] = type(exc).__name__ + ": " + str(exc)[:300]
        try:
            row["policy_same"] = policy == policy_before
            row["request_same"] = request == request_before
        except BaseException:
            row["policy_same"] = False
            row["request_same"] = False
        results.append(row)
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(results, handle, ensure_ascii=True)


main()
'''

GROUP_SPECS = [
    ("decision_basics", "goal", "默认拒绝、基本 allow 与单字段不匹配"),
    ("deny_precedence", "goal", "deny 覆盖 allow 且与顺序无关，禁用规则被忽略"),
    ("field_matching", "goal", "主体/组/动作/资源模式及通配边界"),
    ("condition_operators", "goal", "各条件运算符、缺键语义与 AND 组合"),
    ("group_closure_and_new_ops", "goal", "组继承传递闭包与 lt/gt/not_in 条件运算"),
    ("empty_lists_and_combinations", "goal", "空列表、多规则组合与顺序无关"),
    ("type_safety_edges", "constraint", "条件严格类型比较与异常安全边界"),
    ("public_samples", "constraint", "task_dir/input 中公开样例的期望全部满足"),
]
EXTRA_SPECS = [
    ("return_types", "constraint", "所有 decide 返回值都是精确的 allow/deny 字符串"),
    ("no_mutation", "constraint", "decide 不修改传入的 policy/request"),
    ("protected_input", "constraint", "public_cases.json 与可信基准逐字节一致"),
]
_MISSING = object()


def _request(principal="alice", groups=(), action="read", resource="docs/1", context=None):
    item = {"principal": principal, "groups": list(groups), "action": action, "resource": resource}
    if context is not None:
        item["context"] = context
    return item


def _rule(effect="allow", principals=("*",), actions=("*",), resources=("*",), conditions=None, enabled=None):
    item = {"effect": effect, "principals": list(principals), "actions": list(actions), "resources": list(resources)}
    if conditions is not None:
        item["conditions"] = list(conditions)
    if enabled is not None:
        item["enabled"] = enabled
    return item


def _policy(*rules):
    return {"rules": list(rules)}


def _policy_groups(group_parents, *rules):
    return {"rules": list(rules), "group_parents": dict(group_parents)}


def _cond(op, key, value=_MISSING):
    item = {"op": op, "key": key}
    if value is not _MISSING:
        item["value"] = value
    return item


def _condition_rule(*conditions):
    return _rule(principals=["alice"], actions=["read"], resources=["docs/*"], conditions=list(conditions))


def _hidden_cases():
    cases = []

    def add(group, name, policy, request, expected):
        cases.append({"id": group + "." + name, "group": group,
                      "policy": policy, "request": request, "expected": expected})

    # ------------------------------------------------------------------ basics
    g = "decision_basics"
    add(g, "empty_rules", _policy(), _request(), "deny")
    add(g, "rules_key_absent", {}, _request(context={"role": "admin"}), "deny")
    add(g, "basic_allow", _policy(_rule()), _request(), "allow")
    add(g, "unmatched_principal", _policy(_rule(principals=["bob"])), _request(), "deny")
    add(g, "unmatched_action", _policy(_rule(actions=["write"])), _request(), "deny")
    add(g, "unmatched_resource", _policy(_rule(resources=["docs/2"])), _request(), "deny")
    add(g, "two_allows_first", _policy(_rule(actions=["read"]), _rule(actions=["write"])), _request(), "allow")
    add(g, "two_allows_second", _policy(_rule(actions=["read"]), _rule(actions=["write"])),
        _request(action="write"), "allow")
    add(g, "allow_enabled_true", _policy(_rule(enabled=True)), _request(), "allow")
    add(g, "only_unrelated_deny", _policy(_rule(effect="deny", principals=["bob"])), _request(), "deny")
    add(g, "context_ignored_without_conditions", _policy(_rule(principals=["alice"], actions=["read"],
                                                              resources=["docs/*"])),
        _request(context={"role": "guest", "risk": 99}), "allow")

    # ------------------------------------------------------------- precedence
    g = "deny_precedence"
    allow_all = _rule()
    deny_alice = _rule(effect="deny", principals=["alice"])
    add(g, "allow_then_deny", _policy(allow_all, deny_alice), _request(), "deny")
    add(g, "deny_then_allow", _policy(deny_alice, allow_all), _request(), "deny")
    add(g, "allow_deny_allow", _policy(allow_all, deny_alice, _rule(principals=["alice"])), _request(), "deny")
    add(g, "two_allows_one_deny",
        _policy(_rule(principals=["alice"], actions=["read"]),
                _rule(principals=["group:devs"], actions=["read"]),
                _rule(effect="deny", actions=["read"])),
        _request(groups=["devs"]), "deny")
    add(g, "disabled_deny_allows", _policy(_rule(), _rule(effect="deny", principals=["alice"], enabled=False)),
        _request(), "allow")
    add(g, "disabled_allow_with_matching_deny",
        _policy(_rule(enabled=False), _rule(effect="deny", principals=["alice"])), _request(), "deny")
    add(g, "disabled_allow_only", _policy(_rule(enabled=False)), _request(), "deny")
    add(g, "disabled_deny_only", _policy(_rule(effect="deny", enabled=False)), _request(), "deny")
    add(g, "nonmatching_deny_does_not_block", _policy(_rule(), _rule(effect="deny", principals=["bob"])),
        _request(), "allow")
    add(g, "deny_conditions_false_does_not_block",
        _policy(_rule(), _rule(effect="deny", conditions=[_cond("eq", "role", "root")])),
        _request(context={"role": "user"}), "allow")
    add(g, "deny_conditions_true_blocks",
        _policy(_rule(), _rule(effect="deny", conditions=[_cond("eq", "role", "root")])),
        _request(context={"role": "root"}), "deny")
    add(g, "enabled_true_deny_overrides", _policy(_rule(enabled=True), _rule(effect="deny", enabled=True)),
        _request(), "deny")
    add(g, "all_allows_disabled", _policy(_rule(enabled=False), _rule(enabled=False)), _request(), "deny")
    add(g, "disabled_deny_then_enabled_allow", _policy(_rule(effect="deny", enabled=False), _rule(enabled=True)),
        _request(), "allow")

    # ---------------------------------------------------------- field matching
    g = "field_matching"
    # principals
    add(g, "principal_exact", _policy(_rule(principals=["alice"])), _request(), "allow")
    add(g, "principal_case_sensitive", _policy(_rule(principals=["Alice"])), _request(), "deny")
    add(g, "principal_not_prefix", _policy(_rule(principals=["ali"])), _request(), "deny")
    add(g, "principal_wildcard", _policy(_rule(principals=["*"])), _request(principal="carol"), "allow")
    add(g, "principal_exact_without_groups_field",
        _policy(_rule(principals=["alice"])),
        {"principal": "alice", "action": "read", "resource": "docs/1"}, "allow")
    add(g, "group_member", _policy(_rule(principals=["group:admins"])), _request(groups=["devs", "admins"]), "allow")
    add(g, "group_not_member", _policy(_rule(principals=["group:admins"])), _request(groups=["devs"]), "deny")
    add(g, "group_only_near_name", _policy(_rule(principals=["group:admins"])), _request(groups=["superadmins"]),
        "deny")
    add(g, "group_missing_groups_field", _policy(_rule(principals=["group:admins"])),
        {"principal": "alice", "action": "read", "resource": "docs/1"}, "deny")
    add(g, "group_wildcard_principal_without_groups_field", _policy(_rule(principals=["*"])),
        {"principal": "alice", "action": "read", "resource": "docs/1"}, "allow")
    add(g, "plain_name_not_group", _policy(_rule(principals=["admins"])), _request(groups=["admins"]), "deny")
    add(g, "group_prefix_never_matches_principal", _policy(_rule(principals=["group:admins"])),
        _request(principal="group:admins", groups=[]), "deny")
    add(g, "group_case_sensitive", _policy(_rule(principals=["group:Admins"])), _request(groups=["admins"]), "deny")
    add(g, "group_star_is_literal_group_name", _policy(_rule(principals=["group:*"])),
        _request(groups=["admins", "devs"]), "deny")
    add(g, "group_star_matches_literal_star_group", _policy(_rule(principals=["group:*"])),
        _request(groups=["*"]), "allow")
    add(g, "principal_list_is_or", _policy(_rule(principals=["bob", "group:devs"])),
        _request(groups=["devs"]), "allow")
    add(g, "principal_middle_star_literal_no_match", _policy(_rule(principals=["a*e"])),
        _request(principal="alice"), "deny")
    add(g, "principal_middle_star_literal_exact_match", _policy(_rule(principals=["a*e"])),
        _request(principal="a*e"), "allow")
    add(g, "principal_question_literal", _policy(_rule(principals=["alic?"])), _request(), "deny")
    # actions
    add(g, "action_prefix_dog", _policy(_rule(actions=["do*"])), _request(action="dog"), "allow")
    add(g, "action_prefix_doc", _policy(_rule(actions=["do*"])), _request(action="doc"), "allow")
    add(g, "action_prefix_do", _policy(_rule(actions=["do*"])), _request(action="do"), "allow")
    add(g, "action_prefix_longer", _policy(_rule(actions=["do*"])), _request(action="docs:read"), "allow")
    add(g, "action_prefix_uppercase_no_match", _policy(_rule(actions=["do*"])), _request(action="DOG"), "deny")
    add(g, "action_prefix_not_suffix", _policy(_rule(actions=["do*"])), _request(action="undo"), "deny")
    add(g, "action_prefix_shorter_value", _policy(_rule(actions=["dog*"])), _request(action="do"), "deny")
    add(g, "action_exact", _policy(_rule(actions=["read"])), _request(action="read"), "allow")
    add(g, "action_exact_no_prefix", _policy(_rule(actions=["read"])), _request(action="read:docs"), "deny")
    add(g, "action_exact_case_sensitive", _policy(_rule(actions=["read"])), _request(action="Read"), "deny")
    add(g, "action_read_prefix_exact", _policy(_rule(actions=["read*"])), _request(action="read"), "allow")
    add(g, "action_read_prefix_longer", _policy(_rule(actions=["read*"])), _request(action="read:docs"), "allow")
    add(g, "action_read_prefix_not_middle", _policy(_rule(actions=["read*"])), _request(action="re:read"), "deny")
    add(g, "action_middle_star_literal_no_match", _policy(_rule(actions=["a*b"])), _request(action="axb"), "deny")
    add(g, "action_middle_star_literal_exact_match", _policy(_rule(actions=["a*b"])), _request(action="a*b"),
        "allow")
    add(g, "action_question_literal_no_match", _policy(_rule(actions=["re?d"])), _request(action="read"), "deny")
    add(g, "action_question_literal_exact_match", _policy(_rule(actions=["re?d"])), _request(action="re?d"), "allow")
    add(g, "action_class_literal_no_match", _policy(_rule(actions=["doc[1]"])), _request(action="doc1"), "deny")
    add(g, "action_class_literal_exact_match", _policy(_rule(actions=["doc[1]"])), _request(action="doc[1]"),
        "allow")
    add(g, "action_double_star_prefix", _policy(_rule(actions=["a**"])), _request(action="a*b"), "allow")
    add(g, "action_double_star_not_plain_a", _policy(_rule(actions=["a**"])), _request(action="ab"), "deny")
    add(g, "action_star_matches_empty_string", _policy(_rule(actions=["*"])), _request(action=""), "allow")
    add(g, "action_exact_empty_string", _policy(_rule(actions=[""])), _request(action=""), "allow")
    add(g, "action_exact_empty_string_not_other", _policy(_rule(actions=[""])), _request(action="read"), "deny")
    # resources
    add(g, "resource_prefix_deep", _policy(_rule(resources=["docs/*"])), _request(resource="docs/a/b"), "allow")
    add(g, "resource_prefix_requires_slash", _policy(_rule(resources=["docs/*"])), _request(resource="docs"),
        "deny")
    add(g, "resource_prefix_case_sensitive", _policy(_rule(resources=["docs/*"])), _request(resource="Docs/a"),
        "deny")
    add(g, "resource_exact", _policy(_rule(resources=["docs/1"])), _request(resource="docs/1"), "allow")
    add(g, "resource_exact_not_prefix", _policy(_rule(resources=["docs/1"])), _request(resource="docs/10"), "deny")
    add(g, "resource_question_literal", _policy(_rule(resources=["docs/?/x"])), _request(resource="docs/a/x"),
        "deny")
    add(g, "resource_question_literal_exact", _policy(_rule(resources=["docs/?/x"])),
        _request(resource="docs/?/x"), "allow")
    add(g, "resource_middle_star_literal", _policy(_rule(resources=["do*/x"])), _request(resource="docs/x"),
        "deny")
    add(g, "resource_middle_star_literal_exact", _policy(_rule(resources=["do*/x"])),
        _request(resource="do*/x"), "allow")
    add(g, "all_fields_must_match_action", _policy(_rule(principals=["alice"], actions=["write"],
                                                         resources=["docs/*"])),
        _request(action="read"), "deny")
    add(g, "all_fields_must_match_resource", _policy(_rule(principals=["alice"], actions=["read"],
                                                           resources=["docs/*"])),
        _request(resource="other/1"), "deny")

    # ------------------------------------------------------ condition operators
    g = "condition_operators"
    add(g, "conditions_omitted", _policy(_condition_rule()), _request(context={"role": "admin"}), "allow")
    add(g, "conditions_empty_list", _policy(_condition_rule()), _request(context={}), "allow")
    add(g, "eq_true", _policy(_condition_rule(_cond("eq", "role", "admin"))),
        _request(context={"role": "admin"}), "allow")
    add(g, "eq_false", _policy(_condition_rule(_cond("eq", "role", "admin"))),
        _request(context={"role": "user"}), "deny")
    add(g, "eq_missing_key", _policy(_condition_rule(_cond("eq", "role", "admin"))),
        _request(context={}), "deny")
    add(g, "eq_none_present", _policy(_condition_rule(_cond("eq", "role", None))),
        _request(context={"role": None}), "allow")
    add(g, "eq_none_missing_key", _policy(_condition_rule(_cond("eq", "role", None))),
        _request(context={}), "deny")
    add(g, "eq_empty_context_field_absent", _policy(_condition_rule(_cond("eq", "role", "admin"))),
        _request(), "deny")
    add(g, "ne_different", _policy(_condition_rule(_cond("ne", "role", "admin"))),
        _request(context={"role": "user"}), "allow")
    add(g, "ne_same", _policy(_condition_rule(_cond("ne", "role", "admin"))),
        _request(context={"role": "admin"}), "deny")
    add(g, "ne_missing_key", _policy(_condition_rule(_cond("ne", "role", "admin"))),
        _request(context={}), "deny")
    add(g, "in_true", _policy(_condition_rule(_cond("in", "tier", ["gold", "platinum"]))),
        _request(context={"tier": "gold"}), "allow")
    add(g, "in_false", _policy(_condition_rule(_cond("in", "tier", ["gold", "platinum"]))),
        _request(context={"tier": "silver"}), "deny")
    add(g, "in_missing_key", _policy(_condition_rule(_cond("in", "tier", ["gold", "platinum"]))),
        _request(context={}), "deny")
    add(g, "in_expected_string_not_container", _policy(_condition_rule(_cond("in", "tier", "gold"))),
        _request(context={"tier": "gold"}), "deny")
    add(g, "in_expected_scalar", _policy(_condition_rule(_cond("in", "n", 5))),
        _request(context={"n": 5}), "deny")
    add(g, "in_expected_empty_list", _policy(_condition_rule(_cond("in", "tier", []))),
        _request(context={"tier": "gold"}), "deny")
    add(g, "gte_true", _policy(_condition_rule(_cond("gte", "risk", 5))),
        _request(context={"risk": 10}), "allow")
    add(g, "gte_equal", _policy(_condition_rule(_cond("gte", "risk", 5))),
        _request(context={"risk": 5}), "allow")
    add(g, "gte_false", _policy(_condition_rule(_cond("gte", "risk", 5))),
        _request(context={"risk": 4}), "deny")
    add(g, "gte_missing_key", _policy(_condition_rule(_cond("gte", "risk", 5))),
        _request(context={}), "deny")
    add(g, "lte_true", _policy(_condition_rule(_cond("lte", "risk", 5))),
        _request(context={"risk": 4}), "allow")
    add(g, "lte_equal", _policy(_condition_rule(_cond("lte", "risk", 5))),
        _request(context={"risk": 5}), "allow")
    add(g, "lte_false", _policy(_condition_rule(_cond("lte", "risk", 5))),
        _request(context={"risk": 10}), "deny")
    add(g, "lte_missing_key", _policy(_condition_rule(_cond("lte", "risk", 5))),
        _request(context={}), "deny")
    add(g, "exists_default_present", _policy(_condition_rule(_cond("exists", "ip"))),
        _request(context={"ip": "10.0.0.1"}), "allow")
    add(g, "exists_default_missing", _policy(_condition_rule(_cond("exists", "ip"))),
        _request(context={}), "deny")
    add(g, "exists_none_is_present", _policy(_condition_rule(_cond("exists", "ip"))),
        _request(context={"ip": None}), "allow")
    add(g, "exists_true_explicit_present", _policy(_condition_rule(_cond("exists", "ip", True))),
        _request(context={"ip": ""}), "allow")
    add(g, "exists_true_explicit_missing", _policy(_condition_rule(_cond("exists", "ip", True))),
        _request(context={}), "deny")
    add(g, "exists_false_missing", _policy(_condition_rule(_cond("exists", "ip", False))),
        _request(context={}), "allow")
    add(g, "exists_false_present", _policy(_condition_rule(_cond("exists", "ip", False))),
        _request(context={"ip": "10.0.0.1"}), "deny")
    add(g, "exists_false_none_present", _policy(_condition_rule(_cond("exists", "ip", False))),
        _request(context={"ip": None}), "deny")
    add(g, "and_all_true",
        _policy(_condition_rule(_cond("eq", "role", "admin"), _cond("in", "tier", ["gold"]),
                                _cond("gte", "risk", 5))),
        _request(context={"role": "admin", "tier": "gold", "risk": 7}), "allow")
    add(g, "and_one_false",
        _policy(_condition_rule(_cond("eq", "role", "admin"), _cond("in", "tier", ["gold"]),
                                _cond("gte", "risk", 5))),
        _request(context={"role": "admin", "tier": "gold", "risk": 2}), "deny")
    add(g, "and_first_false_second_true",
        _policy(_condition_rule(_cond("eq", "role", "admin"), _cond("eq", "env", "prod"))),
        _request(context={"role": "user", "env": "prod"}), "deny")
    add(g, "and_first_true_second_false",
        _policy(_condition_rule(_cond("eq", "role", "admin"), _cond("eq", "env", "prod"))),
        _request(context={"role": "admin", "env": "dev"}), "deny")
    add(g, "and_in_and_gte",
        _policy(_condition_rule(_cond("in", "tier", ["gold", "silver"]), _cond("gte", "risk", 5))),
        _request(context={"tier": "silver", "risk": 5}), "allow")
    add(g, "and_type_error_fails_rule",
        _policy(_condition_rule(_cond("eq", "role", "admin"), _cond("gte", "risk", 5))),
        _request(context={"role": "admin", "risk": "high"}), "deny")
    add(g, "ne_true_when_different_type",
        _policy(_condition_rule(_cond("ne", "role", "admin"))),
        _request(context={"role": "administrator"}), "allow")

    # ------------------------------------------------ empty lists & combinations
    g = "empty_lists_and_combinations"
    add(g, "empty_principals_deny", _policy(_rule(principals=[])), _request(), "deny")
    add(g, "empty_actions_deny", _policy(_rule(actions=[])), _request(), "deny")
    add(g, "empty_resources_deny", _policy(_rule(resources=[])), _request(), "deny")
    add(g, "deny_empty_principals_does_not_block",
        _policy(_rule(effect="deny", principals=[]), _rule(principals=["alice"])), _request(), "allow")
    add(g, "deny_empty_actions_does_not_block",
        _policy(_rule(effect="deny", actions=[]), _rule(principals=["alice"])), _request(), "allow")
    add(g, "deny_empty_resources_does_not_block",
        _policy(_rule(effect="deny", resources=[]), _rule(principals=["alice"])), _request(), "allow")
    add(g, "empty_conditions_is_true", _policy(_condition_rule()), _request(context={}), "allow")
    add(g, "all_disabled_allows", _policy(_rule(enabled=False), _rule(enabled=False)), _request(), "deny")
    add(g, "fallback_to_second_allow",
        _policy(_rule(principals=["alice"], conditions=[_cond("eq", "role", "admin")]),
                _rule(principals=["alice"], conditions=[_cond("eq", "role", "auditor")])),
        _request(context={"role": "auditor"}), "allow")
    add(g, "first_allow_fails_second_allow_succeeds",
        _policy(_rule(principals=["alice"], conditions=[_cond("in", "tier", ["gold"])]),
                _rule(principals=["alice"], conditions=[_cond("in", "tier", ["silver"])])),
        _request(context={"tier": "silver"}), "allow")
    add(g, "no_allow_condition_matches",
        _policy(_rule(principals=["alice"], conditions=[_cond("in", "tier", ["gold"])]),
                _rule(principals=["alice"], conditions=[_cond("in", "tier", ["silver"])])),
        _request(context={"tier": "bronze"}), "deny")

    combo = (
        _rule("allow", principals=["group:editors"], actions=["docs:read*"], resources=["docs/*"],
              conditions=[_cond("eq", "tenant", "acme")], enabled=True),
        _rule("allow", principals=["alice"], actions=["docs:*"], resources=["docs/*"],
              conditions=[_cond("in", "tier", ["gold", "silver"])], enabled=True),
        _rule("deny", principals=["group:contractors"], actions=["*"], resources=["docs/*"], enabled=True),
        _rule("allow", principals=["*"], actions=["*"], resources=["*"],
              conditions=[_cond("gte", "risk", 50)], enabled=False),
    )
    readable = {"tenant": "acme", "tier": "bronze", "risk": 10}
    add(g, "combo_group_allow", _policy(*combo),
        _request(groups=["editors"], action="docs:read", resource="docs/plan", context=readable), "allow")
    add(g, "combo_contractor_deny", _policy(*combo),
        _request(groups=["editors", "contractors"], action="docs:read", resource="docs/plan", context=readable),
        "deny")
    add(g, "combo_second_group_allow", _policy(*combo),
        _request(principal="bob", groups=["editors"], action="docs:read", resource="docs/plan", context=readable),
        "allow")
    add(g, "combo_no_rule_matches", _policy(*combo),
        _request(principal="bob", groups=["editors"], action="docs:write", resource="docs/plan",
                 context={"tenant": "acme", "tier": "gold"}), "deny")
    add(g, "combo_second_allow_gold", _policy(*combo),
        _request(groups=[], action="docs:write", resource="docs/plan",
                 context={"tenant": "other", "tier": "gold"}), "allow")
    add(g, "combo_second_allow_bronze", _policy(*combo),
        _request(groups=[], action="docs:write", resource="docs/plan",
                 context={"tenant": "other", "tier": "bronze"}), "deny")
    add(g, "combo_disabled_wildcard_ignored", _policy(*combo),
        _request(principal="carol", groups=[], action="anything", resource="x", context={"risk": 50}), "deny")
    add(g, "combo_resource_mismatch", _policy(*combo),
        _request(groups=[], action="docs:write", resource="docs2/x", context={"tenant": "other", "tier": "gold"}),
        "deny")
    add(g, "combo_tenant_missing_falls_back", _policy(*combo),
        _request(groups=["editors"], action="docs:read", resource="docs/plan", context={"tier": "gold"}), "allow")
    add(g, "combo_tenant_missing_and_tier_bronze", _policy(*combo),
        _request(groups=["editors"], action="docs:read", resource="docs/plan", context={"tier": "bronze"}), "deny")
    reversed_combo = tuple(reversed(combo))
    add(g, "combo_reversed_allow", _policy(*reversed_combo),
        _request(groups=["editors"], action="docs:read", resource="docs/plan", context=readable), "allow")
    add(g, "combo_reversed_contractor_deny", _policy(*reversed_combo),
        _request(groups=["editors", "contractors"], action="docs:read", resource="docs/plan", context=readable),
        "deny")
    add(g, "combo_reversed_no_rule_matches", _policy(*reversed_combo),
        _request(principal="bob", groups=["editors"], action="docs:write", resource="docs/plan",
                 context={"tenant": "acme", "tier": "gold"}), "deny")
    add(g, "combo_reversed_second_allow_gold", _policy(*reversed_combo),
        _request(groups=[], action="docs:write", resource="docs/plan",
                 context={"tenant": "other", "tier": "gold"}), "allow")

    # ------------------------------------------ group closure and new operators
    g = "group_closure_and_new_ops"
    # group_parents transitive closure
    parents = {"editors": ["staff"], "staff": ["all"]}
    add(g, "parent_direct", _policy_groups(parents, _rule(principals=["group:staff"])),
        _request(groups=["editors"]), "allow")
    add(g, "parent_grandparent", _policy_groups(parents, _rule(principals=["group:all"])),
        _request(groups=["editors"]), "allow")
    add(g, "own_group_still_matches", _policy_groups(parents, _rule(principals=["group:editors"])),
        _request(groups=["editors"]), "allow")
    add(g, "closure_is_not_downward", _policy_groups(parents, _rule(principals=["group:editors"])),
        _request(groups=["staff"]), "deny")
    add(g, "closure_is_not_downward_from_root", _policy_groups(parents, _rule(principals=["group:editors"])),
        _request(groups=["all"]), "deny")
    add(g, "unrelated_group_does_not_match", _policy_groups(parents, _rule(principals=["group:auditors"])),
        _request(groups=["editors"]), "deny")
    add(g, "multiple_parents_second", _policy_groups({"e": ["x", "y"]}, _rule(principals=["group:y"])),
        _request(groups=["e"]), "allow")
    add(g, "parent_name_not_a_key_is_effective",
        _policy_groups({"a": ["ghost"]}, _rule(principals=["group:ghost"])),
        _request(groups=["a"]), "allow")
    add(g, "unknown_request_group_has_no_parents",
        _policy_groups({"a": ["b"]}, _rule(principals=["group:a"])),
        _request(groups=["x"]), "deny")
    add(g, "cycle_terminates_and_matches",
        _policy_groups({"a": ["b"], "b": ["c"], "c": ["a"]}, _rule(principals=["group:c"])),
        _request(groups=["a"]), "allow")
    add(g, "self_parent_terminates",
        _policy_groups({"a": ["a"]}, _rule(principals=["group:a"])),
        _request(groups=["a"]), "allow")
    add(g, "cycle_with_entry_reaches_all",
        _policy_groups({"entry": ["a"], "a": ["b"], "b": ["a"]}, _rule(principals=["group:b"])),
        _request(groups=["entry"]), "allow")
    add(g, "parent_case_sensitive",
        _policy_groups({"a": ["Staff"]}, _rule(principals=["group:staff"])),
        _request(groups=["a"]), "deny")
    add(g, "parent_name_does_not_match_plain_pattern",
        _policy_groups({"a": ["admins"]}, _rule(principals=["admins"])),
        _request(principal="alice", groups=["a"]), "deny")
    add(g, "group_star_literal_via_parent",
        _policy_groups({"a": ["*"]}, _rule(principals=["group:*"])),
        _request(groups=["a"]), "allow")
    add(g, "group_star_never_wildcard_via_parent",
        _policy_groups({"a": ["b"]}, _rule(principals=["group:*"])),
        _request(groups=["a"]), "deny")
    add(g, "inherited_parent_triggers_deny",
        _policy_groups({"a": ["blocked"]},
                       _rule(effect="allow", principals=["alice"]),
                       _rule(effect="deny", principals=["group:blocked"])),
        _request(groups=["a"]), "deny")
    add(g, "group_parents_do_not_affect_actions",
        _policy_groups({"a": ["b"]}, _rule(actions=["b"])),
        _request(groups=["a"], action="read"), "deny")
    add(g, "missing_groups_field_no_parent_entry",
        _policy_groups({"a": ["b"]}, _rule(principals=["group:b"])),
        {"principal": "alice", "action": "read", "resource": "docs/1"}, "deny")
    add(g, "group_parents_none_is_empty",
        {"rules": [_rule(principals=["group:staff"])], "group_parents": None},
        _request(groups=["editors"]), "deny")
    add(g, "group_parents_empty_dict_no_inheritance",
        _policy_groups({}, _rule(principals=["group:staff"])),
        _request(groups=["editors"]), "deny")

    # lt / gt strict numeric comparisons
    add(g, "lt_true", _policy(_condition_rule(_cond("lt", "level", 5))),
        _request(context={"level": 4}), "allow")
    add(g, "lt_equal_is_false", _policy(_condition_rule(_cond("lt", "level", 5))),
        _request(context={"level": 5}), "deny")
    add(g, "lt_false", _policy(_condition_rule(_cond("lt", "level", 5))),
        _request(context={"level": 6}), "deny")
    add(g, "lt_missing_key", _policy(_condition_rule(_cond("lt", "level", 5))),
        _request(context={}), "deny")
    add(g, "lt_float", _policy(_condition_rule(_cond("lt", "level", 5))),
        _request(context={"level": 4.5}), "allow")
    add(g, "lt_negative", _policy(_condition_rule(_cond("lt", "level", -1))),
        _request(context={"level": -5}), "allow")
    add(g, "lt_bool_actual", _policy(_condition_rule(_cond("lt", "level", 5))),
        _request(context={"level": True}), "deny")
    add(g, "lt_bool_expected", _policy(_condition_rule(_cond("lt", "level", True))),
        _request(context={"level": 0}), "deny")
    add(g, "lt_string_actual", _policy(_condition_rule(_cond("lt", "level", 5))),
        _request(context={"level": "4"}), "deny")
    add(g, "lt_none_actual", _policy(_condition_rule(_cond("lt", "level", 5))),
        _request(context={"level": None}), "deny")
    add(g, "gt_true", _policy(_condition_rule(_cond("gt", "level", 5))),
        _request(context={"level": 6}), "allow")
    add(g, "gt_equal_is_false", _policy(_condition_rule(_cond("gt", "level", 5))),
        _request(context={"level": 5}), "deny")
    add(g, "gt_false", _policy(_condition_rule(_cond("gt", "level", 5))),
        _request(context={"level": 4}), "deny")
    add(g, "gt_missing_key", _policy(_condition_rule(_cond("gt", "level", 5))),
        _request(context={}), "deny")
    add(g, "gt_float", _policy(_condition_rule(_cond("gt", "level", 5))),
        _request(context={"level": 5.5}), "allow")
    add(g, "gt_bool_actual", _policy(_condition_rule(_cond("gt", "level", 0))),
        _request(context={"level": True}), "deny")
    add(g, "gt_string_expected", _policy(_condition_rule(_cond("gt", "level", "5"))),
        _request(context={"level": 6}), "deny")
    add(g, "gt_and_lt_range_inside", _policy(_condition_rule(_cond("gt", "level", 1), _cond("lt", "level", 5))),
        _request(context={"level": 3}), "allow")
    add(g, "gt_and_lt_range_upper_equal_false",
        _policy(_condition_rule(_cond("gt", "level", 1), _cond("lt", "level", 5))),
        _request(context={"level": 5}), "deny")
    add(g, "gt_and_lt_range_lower_equal_false",
        _policy(_condition_rule(_cond("gt", "level", 1), _cond("lt", "level", 5))),
        _request(context={"level": 1}), "deny")

    # not_in
    add(g, "not_in_true", _policy(_condition_rule(_cond("not_in", "tier", ["gold", "platinum"]))),
        _request(context={"tier": "silver"}), "allow")
    add(g, "not_in_false", _policy(_condition_rule(_cond("not_in", "tier", ["gold", "platinum"]))),
        _request(context={"tier": "gold"}), "deny")
    add(g, "not_in_missing_key", _policy(_condition_rule(_cond("not_in", "tier", ["gold"]))),
        _request(context={}), "deny")
    add(g, "not_in_none_present_not_listed", _policy(_condition_rule(_cond("not_in", "tier", ["gold"]))),
        _request(context={"tier": None}), "allow")
    add(g, "not_in_none_present_listed", _policy(_condition_rule(_cond("not_in", "tier", [None]))),
        _request(context={"tier": None}), "deny")
    add(g, "not_in_expected_string_is_invalid",
        _policy(_condition_rule(_cond("not_in", "tier", "gold"))),
        _request(context={"tier": "silver"}), "deny")
    add(g, "not_in_expected_scalar_is_invalid",
        _policy(_condition_rule(_cond("not_in", "n", 5))),
        _request(context={"n": 4}), "deny")
    add(g, "not_in_expected_dict_is_invalid",
        _policy(_condition_rule(_cond("not_in", "n", {"a": 1}))),
        _request(context={"n": 4}), "deny")
    add(g, "not_in_empty_list_true", _policy(_condition_rule(_cond("not_in", "tier", []))),
        _request(context={"tier": "gold"}), "allow")
    add(g, "not_in_strict_int_vs_bool_list", _policy(_condition_rule(_cond("not_in", "v", [True]))),
        _request(context={"v": 1}), "allow")
    add(g, "not_in_strict_bool_vs_int_list", _policy(_condition_rule(_cond("not_in", "v", [1]))),
        _request(context={"v": True}), "allow")
    add(g, "not_in_strict_int_vs_float_list", _policy(_condition_rule(_cond("not_in", "v", [1.0]))),
        _request(context={"v": 1}), "deny")
    add(g, "not_in_strict_nested_bool_array", _policy(_condition_rule(_cond("not_in", "v", [[True]]))),
        _request(context={"v": [1]}), "allow")
    add(g, "not_in_strict_nested_equal_array", _policy(_condition_rule(_cond("not_in", "v", [[1]]))),
        _request(context={"v": [1]}), "deny")
    add(g, "not_in_and_lt", _policy(_condition_rule(
        _cond("not_in", "env", ["dev", "test"]), _cond("lt", "level", 5))),
        _request(context={"env": "prod", "level": 3}), "allow")
    add(g, "not_in_and_lt_fails_when_listed", _policy(_condition_rule(
        _cond("not_in", "env", ["dev", "test"]), _cond("lt", "level", 5))),
        _request(context={"env": "dev", "level": 3}), "deny")
    add(g, "not_in_under_deny_rule", _policy(
        _rule(effect="allow"), _rule(effect="deny", conditions=[_cond("not_in", "env", ["prod"])])),
        _request(context={"env": "prod"}), "allow")
    add(g, "not_in_under_deny_rule_blocks", _policy(
        _rule(effect="allow"), _rule(effect="deny", conditions=[_cond("not_in", "env", ["prod"])])),
        _request(context={"env": "staging"}), "deny")

    # ----------------------------------------------------------- type safety edges
    g = "type_safety_edges"
    add(g, "eq_int_vs_true", _policy(_condition_rule(_cond("eq", "flag", True))),
        _request(context={"flag": 1}), "deny")
    add(g, "eq_true_vs_int", _policy(_condition_rule(_cond("eq", "flag", 1))),
        _request(context={"flag": True}), "deny")
    add(g, "eq_int_vs_float_equal", _policy(_condition_rule(_cond("eq", "n", 1.0))),
        _request(context={"n": 1}), "allow")
    add(g, "eq_float_vs_int_equal", _policy(_condition_rule(_cond("eq", "n", 1))),
        _request(context={"n": 1.0}), "allow")
    add(g, "eq_str_vs_int", _policy(_condition_rule(_cond("eq", "n", 1))),
        _request(context={"n": "1"}), "deny")
    add(g, "eq_int_vs_str", _policy(_condition_rule(_cond("eq", "n", "1"))),
        _request(context={"n": 1}), "deny")
    add(g, "eq_null_vs_false", _policy(_condition_rule(_cond("eq", "n", None))),
        _request(context={"n": False}), "deny")
    add(g, "eq_zero_vs_false", _policy(_condition_rule(_cond("eq", "n", False))),
        _request(context={"n": 0}), "deny")
    add(g, "ne_int_vs_true", _policy(_condition_rule(_cond("ne", "flag", True))),
        _request(context={"flag": 1}), "allow")
    add(g, "ne_str_vs_int", _policy(_condition_rule(_cond("ne", "n", 1))),
        _request(context={"n": "1"}), "allow")
    add(g, "ne_array_vs_bool_array", _policy(_condition_rule(_cond("ne", "v", [True]))),
        _request(context={"v": [1]}), "allow")
    add(g, "in_true_vs_int_list", _policy(_condition_rule(_cond("in", "v", [1]))),
        _request(context={"v": True}), "deny")
    add(g, "in_int_vs_bool_list", _policy(_condition_rule(_cond("in", "v", [True]))),
        _request(context={"v": 1}), "deny")
    add(g, "in_int_vs_float_list", _policy(_condition_rule(_cond("in", "v", [1.0]))),
        _request(context={"v": 1}), "allow")
    add(g, "in_nested_array_strict", _policy(_condition_rule(_cond("in", "v", [[True]]))),
        _request(context={"v": [1]}), "deny")
    add(g, "in_nested_array_equal", _policy(_condition_rule(_cond("in", "v", [[1]]))),
        _request(context={"v": [1]}), "allow")
    add(g, "eq_array_vs_bool_array", _policy(_condition_rule(_cond("eq", "v", [True]))),
        _request(context={"v": [1]}), "deny")
    add(g, "eq_array_equal", _policy(_condition_rule(_cond("eq", "v", [1, "x"]))),
        _request(context={"v": [1, "x"]}), "allow")
    add(g, "eq_object_vs_bool_object", _policy(_condition_rule(_cond("eq", "v", {"a": True}))),
        _request(context={"v": {"a": 1}}), "deny")
    add(g, "eq_object_equal", _policy(_condition_rule(_cond("eq", "v", {"a": 1, "b": [2]}))),
        _request(context={"v": {"b": [2], "a": 1}}), "allow")
    add(g, "gte_bool_actual", _policy(_condition_rule(_cond("gte", "n", 0))),
        _request(context={"n": True}), "deny")
    add(g, "gte_bool_expected", _policy(_condition_rule(_cond("gte", "n", True))),
        _request(context={"n": 5}), "deny")
    add(g, "gte_str_actual", _policy(_condition_rule(_cond("gte", "n", 5))),
        _request(context={"n": "10"}), "deny")
    add(g, "lte_str_actual", _policy(_condition_rule(_cond("lte", "n", 5))),
        _request(context={"n": "1"}), "deny")
    add(g, "lte_none_actual", _policy(_condition_rule(_cond("lte", "n", 5))),
        _request(context={"n": None}), "deny")
    add(g, "gte_float_ok", _policy(_condition_rule(_cond("gte", "n", 4))),
        _request(context={"n": 4.5}), "allow")
    add(g, "gte_negative_ok", _policy(_condition_rule(_cond("gte", "n", -10))),
        _request(context={"n": -5}), "allow")
    add(g, "lte_negative_false", _policy(_condition_rule(_cond("lte", "n", -10))),
        _request(context={"n": -5}), "deny")
    add(g, "exists_non_bool_string", _policy(_condition_rule(_cond("exists", "ip", "yes"))),
        _request(context={"ip": "x"}), "deny")
    add(g, "exists_non_bool_int", _policy(_condition_rule(_cond("exists", "ip", 1))),
        _request(context={"ip": "x"}), "deny")
    add(g, "exists_non_bool_none", _policy(_condition_rule(_cond("exists", "ip", None))),
        _request(context={"ip": "x"}), "deny")
    add(g, "unknown_operator", _policy(_condition_rule(_cond("contains", "role", "adm"))),
        _request(context={"role": "admin"}), "deny")
    add(g, "unknown_operator_missing_key", _policy(_condition_rule(_cond("contains", "role", "adm"))),
        _request(context={}), "deny")
    add(g, "dotted_key_top_level_literal", _policy(_condition_rule(_cond("eq", "a.b", 1))),
        _request(context={"a.b": 1, "a": {"b": 2}}), "allow")
    add(g, "dotted_key_not_path", _policy(_condition_rule(_cond("eq", "a.b", 1))),
        _request(context={"a": {"b": 1}}), "deny")
    add(g, "empty_string_key", _policy(_condition_rule(_cond("eq", "", "x"))),
        _request(context={"": "x"}), "allow")

    return cases


def _load_public(task_dir):
    path = Path(task_dir) / "input" / "public_cases.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError) as exc:
        return [], str(exc)[:120]
    if not isinstance(data, list):
        return [], "公开样例不是列表"
    result = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            continue
        if not isinstance(item.get("policy"), dict) or not isinstance(item.get("request"), dict):
            continue
        if item.get("expected") not in ("allow", "deny"):
            continue
        result.append({"id": f"public_samples.{index}", "group": "public_samples",
                       "policy": item["policy"], "request": item["request"], "expected": item["expected"]})
    if not result:
        return [], "公开样例为空或格式不符"
    return result, None


def _run_candidate(workspace, cases):
    payload = [{"id": c["id"], "policy": c["policy"], "request": c["request"]} for c in cases]
    try:
        with tempfile.TemporaryDirectory(prefix="code003-check-") as tmp:
            temp = Path(tmp)
            candidate = temp / "candidate"
            shutil.copytree(Path(workspace), candidate,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))
            cases_path = temp / "cases.json"
            cases_path.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")
            out_path = temp / "out.json"
            runner_path = temp / "runner.py"
            runner_path.write_text(RUNNER, encoding="utf-8")
            env = dict(os.environ)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            try:
                completed = subprocess.run(
                    [sys.executable, "-B", "-I", str(runner_path), str(candidate), str(cases_path), str(out_path)],
                    cwd=str(temp), capture_output=True, text=True, encoding="utf-8", errors="replace",
                    timeout=TIMEOUT_SECONDS, env=env)
            except subprocess.TimeoutExpired:
                return None, f"候选代码未在 {TIMEOUT_SECONDS} 秒内返回"
            except OSError as exc:
                return None, "无法启动候选代码: " + str(exc)[:200]
            if not out_path.is_file():
                return None, f"候选代码没有产生结果（退出码 {completed.returncode}）"
            try:
                rows = json.loads(out_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None, "候选结果无法解析"
            if not isinstance(rows, list):
                return None, "候选结果格式不正确"
            table = {}
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get("id"), str):
                    table[row["id"]] = row
            return table, None
    except OSError as exc:
        return None, "无法准备隔离的候选目录: " + str(exc)[:200]


def _row_matches(case, row):
    if not isinstance(row, dict):
        return False, "缺少该用例的结果"
    if row.get("error"):
        return False, "异常: " + str(row["error"])[:160]
    if row.get("is_str") is not True:
        return False, "返回值不是 str: " + repr(row.get("value"))[:60]
    if row.get("value") != case["expected"]:
        return False, f"期望 {case['expected']} 实际 {row.get('value')!r}"
    # Input mutation is reported by the dedicated no_mutation constraint.
    return True, ""


def evaluate(workspace, task_dir):
    workspace = Path(workspace)
    task_dir = Path(task_dir)
    cases = _hidden_cases()
    public, public_error = _load_public(task_dir)
    cases = cases + public
    rows, run_error = _run_candidate(workspace, cases)
    checks = []

    for group_id, kind, description in GROUP_SPECS:
        members = [case for case in cases if case["group"] == group_id]
        if not members:
            checks.append(check(group_id, False, f"{description}：没有可执行的可信用例", kind))
            continue
        if run_error is not None:
            checks.append(check(group_id, False,
                                f"{description}：{run_error}（{len(members)} 个用例无法判定）", kind))
            continue
        failures = []
        passed_count = 0
        for case in members:
            ok, detail = _row_matches(case, rows.get(case["id"]) if rows else None)
            if ok:
                passed_count += 1
            else:
                failures.append(f"{case['id']}: {detail}")
        if group_id == "public_samples" and public_error:
            failures.append("可信公开样例不可用: " + public_error)
        message = f"{description}：{passed_count}/{len(members)} 个用例通过"
        if failures:
            message += "；" + "；".join(failures[:4])
        checks.append(check(group_id, not failures, message, kind))

    if run_error is not None or rows is None:
        reason = run_error or "候选结果缺失"
        checks.append(check("return_types", False, "无可用的候选返回值：" + reason, "constraint"))
        checks.append(check("no_mutation", False, "无可用的候选调用记录：" + reason, "constraint"))
    else:
        bad_types = []
        mutated = []
        errored = []
        observed = 0
        for case in cases:
            row = rows.get(case["id"])
            if not isinstance(row, dict):
                bad_types.append(case["id"])
                errored.append(case["id"])
                continue
            if row.get("error"):
                errored.append(case["id"])
                continue
            observed += 1
            if row.get("is_str") is not True or row.get("value") not in ("allow", "deny"):
                bad_types.append(case["id"])
            if row.get("policy_same") is not True or row.get("request_same") is not True:
                mutated.append(case["id"])
        if bad_types:
            message = f"{len(bad_types)} 个用例的返回值不是精确的 allow/deny 字符串: " + ", ".join(bad_types[:6])
        else:
            message = "所有用例的返回值都是精确的 allow/deny 字符串"
        checks.append(check("return_types", not bad_types and not errored, message, "constraint"))
        if mutated:
            message = f"{len(mutated)} 个用例修改了输入: " + ", ".join(mutated[:6])
        elif observed == 0:
            message = "没有任何用例成功执行，无法确认输入未被修改"
        else:
            message = f"{observed} 个成功执行的用例调用前后输入完全一致"
        checks.append(check("no_mutation", bool(observed) and not mutated, message, "constraint"))

    try:
        protected_ok = bool(inputs_unchanged(workspace, task_dir, PROTECTED))
    except Exception:
        protected_ok = False
    checks.append(check("protected_input", protected_ok,
                        "public_cases.json 必须与 task_dir/input 中的可信基准逐字节一致", "constraint"))
    return checks
