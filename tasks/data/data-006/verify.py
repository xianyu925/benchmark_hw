from bench.checks import check, output_json, inputs_unchanged

# Independently obtained by exhaustive enumeration of server-zone assignments and
# exact conflict-aware packing feasibility for this fixed instance.
OPTIMAL_COST_CENTS = 257500
FIELDS = {"total_cost_cents", "assignments"}
ASSIGNMENT_FIELDS = {"server_id", "zone", "workload_ids"}


def evaluate(workspace, task_dir):
    workloads = output_json(task_dir / "input" / "workloads.json") or []
    servers = output_json(task_dir / "input" / "servers.json") or []
    conflicts = output_json(task_dir / "input" / "conflicts.json") or []
    by_workload = {item["workload_id"]: item for item in workloads}
    by_server = {item["server_id"]: item for item in servers}
    conflict_map = {}
    for left, right in conflicts:
        conflict_map.setdefault(left, set()).add(right)
        conflict_map.setdefault(right, set()).add(left)
    plan = output_json(workspace / "placement.json")

    shape_ok = isinstance(plan, dict) and set(plan) == FIELDS
    assignments_ok = shape_ok and isinstance(plan.get("assignments"), list) and bool(plan["assignments"])
    total = plan.get("total_cost_cents") if isinstance(plan, dict) else None
    cost_value_ok = type(total) is int and total >= 0
    seen_workloads, seen_servers = [], []
    computed_cost = 0
    capacity_ok = zones_ok = conflicts_ok = True

    if assignments_ok:
        for assignment in plan["assignments"]:
            if not isinstance(assignment, dict) or set(assignment) != ASSIGNMENT_FIELDS:
                assignments_ok = False
                break
            server_id, zone, ids = assignment.get("server_id"), assignment.get("zone"), assignment.get("workload_ids")
            if not isinstance(server_id, str) or server_id not in by_server or not isinstance(zone, str):
                assignments_ok = False
                break
            server = by_server[server_id]
            if zone not in server["allowed_zones"]:
                zones_ok = False
            if (not isinstance(ids, list) or not ids
                    or not all(isinstance(wid, str) and wid in by_workload for wid in ids)):
                assignments_ok = False
                break
            chosen = [by_workload[wid] for wid in ids]
            if any(item["security_zone"] != zone for item in chosen):
                zones_ok = False
            if (sum(item["cpu_units"] for item in chosen) > server["cpu_units"]
                    or sum(item["memory_units"] for item in chosen) > server["memory_units"]
                    or len(chosen) > server["max_workloads"]):
                capacity_ok = False
            for wid in ids:
                if any(other in ids for other in conflict_map.get(wid, set())):
                    conflicts_ok = False
            seen_workloads.extend(ids)
            seen_servers.append(server_id)
            computed_cost += server["monthly_cost_cents"]

    coverage_ok = (assignments_ok and len(seen_workloads) == len(set(seen_workloads)) == len(workloads)
                   and set(seen_workloads) == set(by_workload)
                   and len(seen_servers) == len(set(seen_servers)))
    cost_consistent = cost_value_ok and assignments_ok and computed_cost == total
    feasible_ok = bool(shape_ok and assignments_ok and zones_ok and capacity_ok and conflicts_ok and coverage_ok)
    optimal_ok = bool(feasible_ok and cost_consistent and total == OPTIMAL_COST_CENTS)
    return [
        check("feasible_placement", feasible_ok, "方案覆盖全部负载一次，单分区、容量与反亲和冲突均合法"),
        check("optimal_cost", optimal_ok, "方案使用服务器月度成本达到该实例的全局最小值"),
        check("readonly_inputs", inputs_unchanged(workspace, task_dir, ["workloads.json", "servers.json", "conflicts.json"]),
              "工作负载、服务器与冲突输入保持原样", "constraint"),
    ]
