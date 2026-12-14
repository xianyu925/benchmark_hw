import copy
from bench.checks import check, output_json

def evaluate(workspace, task_dir):
    actual = output_json(workspace / "state.json")
    expected = copy.deepcopy(output_json(task_dir / "input" / "state.json"))
    target_ids = {101, 104, 106}
    for row in expected["tickets"]:
        if row["id"] in target_ids:
            row["owner"] = "Lin"
            row["tags"].append("needs-review")
    valid = isinstance(actual, dict) and isinstance(actual.get("tickets"), list) and all(isinstance(t, dict) and type(t.get("id")) is int for t in actual["tickets"])
    index = {t["id"]: t for t in actual["tickets"]} if valid else {}
    goals = all(index.get(i, {}).get("owner") == "Lin" and isinstance(index.get(i, {}).get("tags"), list) and "needs-review" in index[i]["tags"] for i in target_ids)
    def normalize(state):
        result = copy.deepcopy(state)
        for row in result["tickets"]:
            if not isinstance(row.get("tags"), list) or not all(isinstance(tag, str) for tag in row["tags"]):
                return None
            row["tags"] = sorted(row["tags"])
        result["tickets"].sort(key=lambda r: r["id"])
        return result
    preserved = valid and len(actual["tickets"]) == len(expected["tickets"]) and normalize(actual) == normalize(expected)
    return [check("targets", goals, "全部目标工单完成分派与加标签"), check("protected_state", preserved, "其他字段、标签及非目标工单完整保留", "constraint")]
