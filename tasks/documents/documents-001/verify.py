from bench.checks import check, output_json, inputs_unchanged

def evaluate(workspace, task_dir):
    rows = output_json(workspace / "decisions.json")
    expected = {"Q1": ("approve", {"N1", "N2"}, {"N1", "N2"}),
                "Q2": ("reject", {"N1"}, {"N1", "N2"}),
                "Q3": ("approve", {"N3", "N2"}, {"N1", "N2", "N3"}),
                "Q4": ("reject", {"N2"}, {"N1", "N2", "N3"})}
    valid = isinstance(rows, list) and len(rows) == 4 and all(isinstance(r, dict) and isinstance(r.get("request_id"), str) for r in rows)
    index = {r["request_id"]: r for r in rows} if valid else {}
    decisions = set(index) == set(expected) and all(index[k].get("decision") == v[0] for k, v in expected.items())
    evidence_ok = set(index) == set(expected)
    for key, (_, required, allowed) in expected.items():
        evidence = index.get(key, {}).get("evidence")
        evidence_ok &= isinstance(evidence, list) and all(isinstance(e, str) for e in evidence)
        if isinstance(evidence, list) and all(isinstance(e, str) for e in evidence):
            evidence_ok &= required <= set(evidence) <= allowed
    return [check("decisions", decisions, "全部申请的决定正确"), check("evidence", evidence_ok, "必要且有效的条款证据", "constraint"),
            check("readonly_inputs", inputs_unchanged(workspace, task_dir, ["rules_v1.md", "rules_v2.md", "requests.json"]), "制度与申请保持原样", "constraint")]
