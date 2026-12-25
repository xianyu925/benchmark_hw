from bench.checks import check, output_json, inputs_unchanged

# Independently obtained by exhaustive enumeration of all truck-zone assignments
# and exact multidimensional bin-packing feasibility for this fixed instance.
OPTIMAL_COST_CENTS = 259000
FIELDS = {"total_cost_cents", "assignments"}
ASSIGNMENT_FIELDS = {"truck_id", "zone", "order_ids"}


def evaluate(workspace, task_dir):
    orders = output_json(task_dir / "input" / "orders.json") or []
    trucks = output_json(task_dir / "input" / "trucks.json") or []
    order_by_id = {order["order_id"]: order for order in orders}
    truck_by_id = {truck["truck_id"]: truck for truck in trucks}
    plan = output_json(workspace / "plan.json")

    shape_ok = isinstance(plan, dict) and set(plan) == FIELDS
    assignments_ok = shape_ok and isinstance(plan.get("assignments"), list) and bool(plan["assignments"])
    total = plan.get("total_cost_cents") if isinstance(plan, dict) else None
    cost_value_ok = type(total) is int and total >= 0
    seen_orders, seen_trucks = [], []
    computed_cost = 0
    capacity_ok = zones_ok = True

    if assignments_ok:
        for assignment in plan["assignments"]:
            if not isinstance(assignment, dict) or set(assignment) != ASSIGNMENT_FIELDS:
                assignments_ok = False
                break
            truck_id, zone, order_ids = (assignment.get("truck_id"), assignment.get("zone"),
                                         assignment.get("order_ids"))
            if not isinstance(truck_id, str) or truck_id not in truck_by_id or not isinstance(zone, str):
                assignments_ok = False
                break
            truck = truck_by_id[truck_id]
            if zone not in truck["allowed_zones"]:
                zones_ok = False
            if (not isinstance(order_ids, list) or not order_ids
                    or not all(isinstance(order_id, str) and order_id in order_by_id for order_id in order_ids)):
                assignments_ok = False
                break
            chosen_orders = [order_by_id[order_id] for order_id in order_ids]
            if any(order["zone"] != zone for order in chosen_orders):
                zones_ok = False
            if (sum(order["volume_liters"] for order in chosen_orders) > truck["volume_liters"]
                    or sum(order["weight_kg"] for order in chosen_orders) > truck["weight_kg"]
                    or len(chosen_orders) > truck["max_orders"]):
                capacity_ok = False
            seen_orders.extend(order_ids)
            seen_trucks.append(truck_id)
            computed_cost += truck["fixed_cost_cents"]

    coverage_ok = (assignments_ok and len(seen_orders) == len(set(seen_orders)) == len(orders)
                   and set(seen_orders) == set(order_by_id)
                   and len(seen_trucks) == len(set(seen_trucks)))
    cost_consistent = cost_value_ok and assignments_ok and computed_cost == total
    feasible_ok = bool(shape_ok and assignments_ok and zones_ok and capacity_ok and coverage_ok)
    optimal_ok = bool(feasible_ok and cost_consistent and total == OPTIMAL_COST_CENTS)

    return [
        check("feasible_plan", feasible_ok, "方案覆盖全部订单一次，单温区、载重、容积与订单数均合法"),
        check("optimal_cost", optimal_ok, "方案使用车辆固定成本达到该实例的全局最小值"),
        check("readonly_inputs", inputs_unchanged(workspace, task_dir, ["orders.json", "trucks.json"]),
              "订单与车辆原始输入保持原样", "constraint"),
    ]
