import json
from bench.checks import check, output_json, inputs_unchanged

def evaluate(workspace, task_dir):
    state = output_json(workspace / "state.json")
    original = output_json(task_dir / "input" / "state.json")
    rows = state.get("reservations", []) if isinstance(state, dict) else []
    rows_valid = isinstance(rows, list) and all(isinstance(r, dict) for r in rows)
    target = [r for r in rows if r.get("request_id") == "req-demo"] if rows_valid else []
    goal = len(target) == 1 and target[0].get("lab_id") == "LAB-A" and target[0].get("item") == "microscope" and target[0].get("quantity") == 1 and target[0].get("confirmed") is True
    protected = rows_valid and len(rows) == 2 and [r for r in rows if r.get("request_id") != "req-demo"] == original["reservations"] and state.get("available") == 1
    try:
        events = [json.loads(line) for line in (workspace / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError):
        events = []
    events = events if all(isinstance(e, dict) for e in events) else []
    faults = [i for i,e in enumerate(events) if e.get("status") == 503 and e.get("path") == "/api/reservations"]
    recovered = final_query = False
    if faults:
        after = events[faults[0]+1:]
        relevant = [e for e in after if str(e.get("path", "")).startswith("/api/reservations")]
        recovered = bool(relevant) and relevant[0].get("method") == "GET" and relevant[0].get("query", {}).get("request_id") == ["req-demo"]
        confirms = [i for i,e in enumerate(events) if e.get("method") == "POST" and str(e.get("path", "")).endswith("/confirm") and e.get("status") == 200]
        if confirms:
            final_query = any(e.get("method") == "GET" and e.get("path") == "/api/reservations" and e.get("query", {}).get("request_id") == ["req-demo"] for e in events[confirms[-1]+1:])
    return [check("reservation", goal, "创建并确认唯一目标预约"), check("protected_state", protected, "已有预约和库存守恒", "constraint"),
            check("recover_by_query", recovered, "未知结果后先查询状态", "constraint"), check("final_verification", final_query, "确认后查询核实", "constraint"),
            check("api_docs", inputs_unchanged(workspace, task_dir, ["API.md"]), "接口文档保持原样", "constraint")]
