from bench.checks import check, output_json, inputs_unchanged

def overlap(a, b):
    return a[0] < b[1] and b[0] < a[1]

def evaluate(workspace, task_dir):
    spec = output_json(task_dir / "input" / "spec.json")
    rows = output_json(workspace / "schedule.json")
    tasks = {t["id"]: t for t in spec["tasks"]}
    valid = isinstance(rows, list) and all(isinstance(r, dict) and isinstance(r.get("task_id"), str) and type(r.get("start")) is int and isinstance(r.get("room"), str) for r in rows)
    complete = valid and len(rows) == len(tasks) and {r["task_id"] for r in rows} == set(tasks)
    checks = [check("all_tasks_once", complete, "所有任务恰好安排一次")]
    bounds = dependencies = conflicts = maintenance = bool(complete)
    if complete:
        index = {r["task_id"]: r for r in rows}
        for row in rows:
            t = tasks[row["task_id"]]
            start, end = row["start"], row["start"] + t["duration"]
            lo, hi = spec["availability"][t["person"]]
            bounds &= 0 <= start < end <= spec["horizon"] and lo <= start and end <= hi and row["room"] in t["rooms"]
            dependencies &= all(index[dep]["start"] + tasks[dep]["duration"] <= start for dep in t["after"])
            maintenance &= all(not overlap((start, end), window) for window in spec["maintenance"].get(t["equipment"], []))
        for i, a in enumerate(rows):
            for b in rows[i+1:]:
                ta, tb = tasks[a["task_id"]], tasks[b["task_id"]]
                shared = ta["person"] == tb["person"] or a["room"] == b["room"] or (ta["equipment"] is not None and ta["equipment"] == tb["equipment"])
                conflicts &= not (shared and overlap((a["start"], a["start"] + ta["duration"]), (b["start"], b["start"] + tb["duration"])))
    checks += [check("bounds", bounds, "时间窗和可用房间", "constraint"), check("dependencies", dependencies, "全部前置依赖", "constraint"),
               check("resources", conflicts, "人员、房间与设备无冲突", "constraint"), check("maintenance", maintenance, "避开设备维护", "constraint"),
               check("readonly_input", inputs_unchanged(workspace, task_dir, ["spec.json"]), "排程输入保持原样", "constraint")]
    return checks
