import json
import sys
from pathlib import Path

w = Path(sys.argv[1])
orders = json.loads((w / "orders.json").read_text(encoding="utf-8"))
trucks = json.loads((w / "trucks.json").read_text(encoding="utf-8"))
zones = sorted({order["zone"] for order in orders})
zone_orders = {zone: [order for order in orders if order["zone"] == zone] for zone in zones}
n = len(trucks)


def pack_assignment(items, selected, vehicles):
    """Return {order_id: truck_index} or None, using exact multidimensional bin packing."""
    if not items:
        return {}
    remaining = [[index, vehicles[index]["volume_liters"], vehicles[index]["weight_kg"],
                  vehicles[index]["max_orders"]] for index in selected]
    if (sum(order["volume_liters"] for order in items) > sum(slot[1] for slot in remaining)
            or sum(order["weight_kg"] for order in items) > sum(slot[2] for slot in remaining)
            or len(items) > sum(slot[3] for slot in remaining)):
        return None
    ordered = sorted(items, key=lambda order: (order["volume_liters"] * order["weight_kg"],
                                               order["volume_liters"], order["order_id"]), reverse=True)
    assignment = {}

    def search(position):
        if position == len(ordered):
            return True
        order = ordered[position]
        tried = set()
        for slot in remaining:
            state = (slot[1], slot[2], slot[3])
            if state in tried:
                continue
            tried.add(state)
            if slot[1] >= order["volume_liters"] and slot[2] >= order["weight_kg"] and slot[3] > 0:
                slot[1] -= order["volume_liters"]
                slot[2] -= order["weight_kg"]
                slot[3] -= 1
                assignment[order["order_id"]] = slot[0]
                if search(position + 1):
                    return True
                del assignment[order["order_id"]]
                slot[1] += order["volume_liters"]
                slot[2] += order["weight_kg"]
                slot[3] += 1
        return False

    return assignment if search(0) else None


def minimal_zone_options(items, eligible, vehicles):
    """All inclusion-minimal subsets of eligible trucks that can pack the zone."""
    volume_total = sum(order["volume_liters"] for order in items)
    weight_total = sum(order["weight_kg"] for order in items)
    minimum_count = len(items)
    minima = []
    costs = {}
    k = len(eligible)
    for local_mask in range(1, 1 << k):
        global_mask = 0
        chosen = []
        for position, truck_index in enumerate(eligible):
            if local_mask >> position & 1:
                global_mask |= 1 << truck_index
                chosen.append(truck_index)
        if any((existing & global_mask) == existing for existing in minima):
            continue
        if sum(vehicles[i]["volume_liters"] for i in chosen) < volume_total:
            continue
        if sum(vehicles[i]["weight_kg"] for i in chosen) < weight_total:
            continue
        if sum(vehicles[i]["max_orders"] for i in chosen) < minimum_count:
            continue
        if pack_assignment(items, chosen, vehicles) is not None:
            minima.append(global_mask)
            costs[global_mask] = sum(vehicles[i]["fixed_cost_cents"] for i in chosen)
    return sorted((cost, mask) for mask, cost in costs.items())


options = {}
for zone in zones:
    eligible = [index for index, truck in enumerate(trucks) if zone in truck["allowed_zones"]]
    options[zone] = minimal_zone_options(zone_orders[zone], eligible, trucks)
    if not options[zone]:
        raise RuntimeError("Zone cannot be packed: " + zone)

# One entry per used-truck mask: (cost, chosen (zone, mask) pairs).
states = {0: (0, [])}
for zone in zones:
    next_states = {}
    for used, (cost, plan) in states.items():
        for zone_cost, mask in options[zone]:
            if used & mask:
                continue
            combined = used | mask
            combined_cost = cost + zone_cost
            old = next_states.get(combined)
            if old is None or combined_cost < old[0]:
                next_states[combined] = (combined_cost, plan + [(zone, mask)])
    states = next_states

best_cost, best_plan = min(states.values(), key=lambda item: item[0])
plan_orders = {}
for zone, mask in best_plan:
    selected = [index for index in range(n) if mask >> index & 1]
    assignment = pack_assignment(zone_orders[zone], selected, trucks)
    for order_id, truck_index in assignment.items():
        plan_orders.setdefault(truck_index, []).append(order_id)

assignment_zones = {}
for zone, mask in best_plan:
    for index in range(n):
        if mask >> index & 1:
            assignment_zones[index] = zone
assignments = [
    {"truck_id": trucks[index]["truck_id"], "zone": assignment_zones[index],
     "order_ids": sorted(order_ids)}
    for index, order_ids in sorted(plan_orders.items())
]
assert len({order_id for row in assignments for order_id in row["order_ids"]}) == len(orders)
assert sum(trucks[index]["fixed_cost_cents"] for index in plan_orders) == best_cost
(w / "plan.json").write_text(json.dumps({"total_cost_cents": best_cost, "assignments": assignments},
                                        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
