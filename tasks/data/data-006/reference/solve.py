import json
import sys
from pathlib import Path

w = Path(sys.argv[1])
workloads = json.loads((w / "workloads.json").read_text(encoding="utf-8"))
servers = json.loads((w / "servers.json").read_text(encoding="utf-8"))
conflict_pairs = json.loads((w / "conflicts.json").read_text(encoding="utf-8"))
zones = sorted({item["security_zone"] for item in workloads})
zone_items = {zone: [item for item in workloads if item["security_zone"] == zone] for zone in zones}
conflicts = {}
for left, right in conflict_pairs:
    conflicts.setdefault(left, set()).add(right)
    conflicts.setdefault(right, set()).add(left)
n = len(servers)


def pack_assignment(items, selected):
    """Return {workload_id: server_index}, honoring capacity and anti-affinity."""
    if not items:
        return {}
    remaining = [[index, servers[index]["cpu_units"], servers[index]["memory_units"],
                  servers[index]["max_workloads"]] for index in selected]
    if (sum(item["cpu_units"] for item in items) > sum(slot[1] for slot in remaining)
            or sum(item["memory_units"] for item in items) > sum(slot[2] for slot in remaining)
            or len(items) > sum(slot[3] for slot in remaining)):
        return None
    ordered = sorted(items, key=lambda item: (item["cpu_units"] * item["memory_units"],
                                               item["cpu_units"], item["workload_id"]), reverse=True)
    assignment = {}
    members = {index: set() for index in selected}

    def search(position):
        if position == len(ordered):
            return True
        item = ordered[position]
        workload_id = item["workload_id"]
        tried = set()
        for slot in remaining:
            state = (slot[1], slot[2], slot[3])
            if state in tried:
                continue
            tried.add(state)
            if (slot[1] >= item["cpu_units"] and slot[2] >= item["memory_units"] and slot[3] > 0
                    and not (members[slot[0]] & conflicts.get(workload_id, set()))):
                slot[1] -= item["cpu_units"]
                slot[2] -= item["memory_units"]
                slot[3] -= 1
                assignment[workload_id] = slot[0]
                members[slot[0]].add(workload_id)
                if search(position + 1):
                    return True
                members[slot[0]].discard(workload_id)
                del assignment[workload_id]
                slot[1] += item["cpu_units"]
                slot[2] += item["memory_units"]
                slot[3] += 1
        return False

    return assignment if search(0) else None


def minimal_zone_options(items, eligible):
    """Inclusion-minimal server subsets that can host the zone's workloads."""
    volume_total = sum(item["cpu_units"] for item in items)
    memory_total = sum(item["memory_units"] for item in items)
    minima, costs = [], {}
    for local_mask in range(1, 1 << len(eligible)):
        global_mask = 0
        chosen = []
        for position, server_index in enumerate(eligible):
            if local_mask >> position & 1:
                global_mask |= 1 << server_index
                chosen.append(server_index)
        if any((existing & global_mask) == existing for existing in minima):
            continue
        if sum(servers[i]["cpu_units"] for i in chosen) < volume_total:
            continue
        if sum(servers[i]["memory_units"] for i in chosen) < memory_total:
            continue
        if sum(servers[i]["max_workloads"] for i in chosen) < len(items):
            continue
        if pack_assignment(items, chosen) is not None:
            minima.append(global_mask)
            costs[global_mask] = sum(servers[i]["monthly_cost_cents"] for i in chosen)
    return sorted((cost, mask) for mask, cost in costs.items())


options = {}
for zone in zones:
    eligible = [index for index, server in enumerate(servers) if zone in server["allowed_zones"]]
    options[zone] = minimal_zone_options(zone_items[zone], eligible)
    if not options[zone]:
        raise RuntimeError("No feasible placement for zone " + zone)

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
placement = {}
for zone, mask in best_plan:
    selected = [index for index in range(n) if mask >> index & 1]
    assignment = pack_assignment(zone_items[zone], selected)
    for workload_id, server_index in assignment.items():
        placement.setdefault(server_index, []).append(workload_id)

server_zone = {}
for zone, mask in best_plan:
    for index in range(n):
        if mask >> index & 1:
            server_zone[index] = zone
assignments = [
    {"server_id": servers[index]["server_id"], "zone": server_zone[index],
     "workload_ids": sorted(workload_ids)}
    for index, workload_ids in sorted(placement.items())
]
assert len({wid for row in assignments for wid in row["workload_ids"]}) == len(workloads)
assert sum(servers[index]["monthly_cost_cents"] for index in placement) == best_cost
(w / "placement.json").write_text(
    json.dumps({"total_cost_cents": best_cost, "assignments": assignments}, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
