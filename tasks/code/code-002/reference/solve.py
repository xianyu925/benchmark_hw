"""Reference solution for code-002: repair the booking modules in the workspace."""
import sys
from pathlib import Path

INTERVALS = '''"""Half-open interval [start, end) helpers."""


def overlaps(a_start, a_end, b_start, b_end):
    return a_start < b_end and b_start < a_end
'''

AVAILABILITY = '''"""Peak concurrent capacity accounting for confirmed bookings."""
from intervals import overlaps


def peak_occupancy(records, resource, start, end):
    events = []
    for record in records:
        if record.get("resource") != resource or record.get("status") != "confirmed":
            continue
        if not overlaps(start, end, record["start"], record["end"]):
            continue
        clipped_start = max(start, record["start"])
        clipped_end = min(end, record["end"])
        if clipped_start >= clipped_end:
            continue
        events.append((clipped_start, record["quantity"]))
        events.append((clipped_end, -record["quantity"]))
    # Sorting (end, -quantity) before (end, +quantity) at the same instant keeps
    # the [start, end) half-open convention at touching boundaries.
    events.sort()
    current = 0
    peak = 0
    for _, delta in events:
        current += delta
        if current > peak:
            peak = current
    return peak
'''

RESERVATION = '''"""Idempotent booking entry point for shared laboratory equipment."""
from availability import peak_occupancy
from planner import plan


def _minute(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer number of minutes")
    return value


def _capacity(capacities, resource):
    if not isinstance(capacities, dict) or resource not in capacities:
        raise ValueError("unknown resource")
    value = capacities[resource]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("capacity must be a non-negative integer")
    return value


def reserve(existing, request, capacities):
    if not isinstance(request, dict):
        raise ValueError("request must be a dict")
    request_id = request.get("request_id")
    if not isinstance(request_id, str) or not request_id:
        raise ValueError("request_id must be a non-empty string")

    # Idempotency depends on request_id alone and is decided before any other check.
    for record in existing:
        if record.get("request_id") == request_id:
            return record, list(existing)

    resource = request.get("resource")
    if not isinstance(resource, str) or not resource:
        raise ValueError("resource must be a non-empty string")
    capacity = _capacity(capacities, resource)
    start = _minute(request.get("start"), "start")
    end = _minute(request.get("end"), "end")
    if start >= end:
        raise ValueError("start must be before end")
    quantity = request.get("quantity")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
        raise ValueError("quantity must be a positive integer")
    if peak_occupancy(existing, resource, start, end) + quantity > capacity:
        raise ValueError("insufficient capacity")

    record = {
        "request_id": request_id,
        "resource": resource,
        "start": start,
        "end": end,
        "quantity": quantity,
        "status": "confirmed",
    }
    return record, list(existing) + [record]
'''

PLANNER = '''"""Exact multi-option, multi-resource booking planner."""
from functools import cmp_to_key

from availability import peak_occupancy


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _capacity(capacities, resource):
    if not isinstance(resource, str) or not resource:
        raise ValueError("resource must be a non-empty string")
    if resource not in capacities:
        raise ValueError("unknown resource")
    value = capacities[resource]
    if not _is_int(value) or value < 0:
        raise ValueError("capacity must be a non-negative integer")
    return value


def _minute(value, name):
    if not _is_int(value) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _validate(existing, candidates, capacities, conflicts):
    if not isinstance(existing, list):
        raise ValueError("existing must be a list")
    if not isinstance(capacities, dict):
        raise ValueError("capacities must be a dict")
    if not isinstance(candidates, list):
        raise ValueError("candidates must be a list")
    existing_ids = set()
    for record in existing:
        if not isinstance(record, dict):
            raise ValueError("existing records must be dicts")
        existing_ids.add(record.get("request_id"))
    seen = set()
    normalized = []
    for cand in candidates:
        if not isinstance(cand, dict):
            raise ValueError("candidate must be a dict")
        if set(cand) != {"request_id", "profit", "options"}:
            raise ValueError("candidate must have exactly request_id, profit and options")
        rid = cand["request_id"]
        if not isinstance(rid, str) or not rid:
            raise ValueError("candidate request_id must be a non-empty string")
        if rid in seen:
            raise ValueError("duplicate candidate request_id")
        if rid in existing_ids:
            raise ValueError("candidate request_id collides with an existing record")
        seen.add(rid)
        profit = cand["profit"]
        if not _is_int(profit) or profit < 1:
            raise ValueError("profit must be a positive integer")
        options = cand["options"]
        if not isinstance(options, list) or not 1 <= len(options) <= 4:
            raise ValueError("options must be a list of 1 to 4 option dicts")
        cleaned = []
        for opt in options:
            if not isinstance(opt, dict):
                raise ValueError("option must be a dict")
            if set(opt) != {"resource", "start", "end", "quantity"}:
                raise ValueError("option must have exactly resource, start, end and quantity")
            resource = opt["resource"]
            _capacity(capacities, resource)
            start = _minute(opt["start"], "start")
            end = _minute(opt["end"], "end")
            if start >= end:
                raise ValueError("start must be before end")
            quantity = opt["quantity"]
            if not _is_int(quantity) or quantity < 1:
                raise ValueError("quantity must be a positive integer")
            cleaned.append({
                "resource": resource,
                "start": start,
                "end": end,
                "quantity": quantity,
            })
        normalized.append({"request_id": rid, "profit": profit, "options": cleaned})
    if conflicts is None:
        conflicts = []
    if not isinstance(conflicts, list):
        raise ValueError("conflicts must be a list")
    edges = set()
    for pair in conflicts:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("each conflict must be a list of two candidate ids")
        left, right = pair
        if not isinstance(left, str) or not isinstance(right, str):
            raise ValueError("conflict ids must be strings")
        if left == right:
            raise ValueError("self-conflict is not allowed")
        if left not in seen or right not in seen:
            raise ValueError("conflict references an unknown candidate id")
        if left > right:
            left, right = right, left
        edges.add((left, right))
    return normalized, edges


def _fits(rem, a, b, q):
    for j in range(a, b):
        if rem[j] < q:
            return False
    return True


def _ratio_cmp(first, second):
    left = first[1] * second[0]
    right = second[1] * first[0]
    if left != right:
        return -1 if left > right else 1
    if first[0] != second[0]:
        return -1 if first[0] < second[0] else 1
    return 0


_RATIO_KEY = cmp_to_key(_ratio_cmp)


def _fractional_upper(mandatory, capacity):
    total_weight = 0
    total_profit = 0
    for weight, profit in mandatory:
        total_weight += weight
        total_profit += profit
    if total_weight <= capacity:
        return total_profit
    items = sorted(mandatory, key=_RATIO_KEY)
    remaining = capacity
    value = 0
    for weight, profit in items:
        if weight <= remaining:
            remaining -= weight
            value += profit
        else:
            value += (remaining * profit) // weight
            break
    return value


def _dominated(options):
    kept = []
    for i, opt in enumerate(options):
        drop = False
        for j, other in enumerate(options):
            if i == j or other[3] != opt[3]:
                continue
            if other[0] >= opt[0] and other[1] <= opt[1] and other[2] <= opt[2]:
                if (other[0] > opt[0] or other[1] < opt[1] or other[2] < opt[2]) or j < i:
                    drop = True
                    break
        if not drop:
            kept.append(opt)
    return kept


class _DSU:
    def __init__(self, size):
        self.parent = list(range(size))

    def find(self, item):
        parent = self.parent
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(self, left, right):
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root != right_root:
            self.parent[right_root] = left_root


def _clique_bound(active, profits, adjacency):
    cliques = []
    total = 0
    for index in active:
        bit = 1 << index
        placed = False
        for position, mask in enumerate(cliques):
            if mask & ~adjacency[index] == 0:
                cliques[position] = mask | bit
                placed = True
                break
        if not placed:
            cliques.append(bit)
            total += profits[index]
    return total


def _solve_component(order, candidates, options, profits, adjacency, initial_rem,
                     ids, has_conflicts):
    rem = list(initial_rem)
    size = len(order)

    def greedy(sequence):
        work = list(initial_rem)
        forbidden = 0
        chosen = []
        gross = 0
        for index in sequence:
            if forbidden >> index & 1:
                continue
            picked = None
            for opt in options[index]:
                if _fits(work, opt[0], opt[1], opt[2]):
                    picked = opt
                    break
            if picked is None:
                continue
            for segment in range(picked[0], picked[1]):
                work[segment] -= picked[2]
            forbidden |= adjacency[index]
            chosen.append((index, picked))
            gross += profits[index]
        return gross, chosen

    best_profit, best_choice = greedy(order)
    if has_conflicts:
        for sequence in (
            sorted(order, key=lambda i: (-profits[i], -bin(adjacency[i]).count("1"), ids[i])),
            sorted(order, key=lambda i: (-profits[i], i)),
            sorted(order, key=lambda i: (-bin(adjacency[i]).count("1"), -profits[i], ids[i])),
        ):
            alternative_profit, alternative_choice = greedy(sequence)
            if alternative_profit > best_profit:
                best_profit, best_choice = alternative_profit, alternative_choice

    touched = set()
    for index in order:
        for opt in options[index]:
            for segment in range(opt[0], opt[1]):
                touched.add(segment)
    scored = []
    for segment in touched:
        demand = 0
        coverers = 0
        for index in order:
            cheapest = None
            for opt in options[index]:
                if opt[0] <= segment < opt[1]:
                    if cheapest is None or opt[2] < cheapest:
                        cheapest = opt[2]
            if cheapest is not None:
                demand += cheapest
                coverers += 1
        if coverers >= 2:
            scored.append((-(demand / (initial_rem[segment] + 1)), -coverers, segment))
    scored.sort()
    critical = [segment for _, _, segment in scored[:10]]

    chosen_stack = []

    def dfs(position, profit_so_far, forbidden):
        nonlocal best_profit, best_choice
        active = []
        remaining_sum = 0
        for offset in range(position, size):
            index = order[offset]
            if forbidden >> index & 1:
                continue
            feasible = []
            for opt in options[index]:
                if _fits(rem, opt[0], opt[1], opt[2]):
                    feasible.append(opt)
            if feasible:
                active.append((offset, index, feasible))
                remaining_sum += profits[index]
        if profit_so_far + remaining_sum <= best_profit:
            return
        if not active:
            best_profit = profit_so_far
            best_choice = list(chosen_stack)
            return

        if has_conflicts and len(active) > 1:
            clique_total = _clique_bound(
                [index for _, index, _ in active], profits, adjacency
            )
            if clique_total < remaining_sum:
                remaining_sum = clique_total
                if profit_so_far + remaining_sum <= best_profit:
                    return

        if critical:
            active_profits = [(index, feasible, profits[index]) for _, index, feasible in active]
            for segment in critical:
                avoid_sum = 0
                mandatory = []
                for index, feasible, gain in active_profits:
                    cheapest = None
                    avoids = False
                    for opt in feasible:
                        if opt[0] <= segment < opt[1]:
                            if cheapest is None or opt[2] < cheapest:
                                cheapest = opt[2]
                        else:
                            avoids = True
                    if avoids:
                        avoid_sum += gain
                    elif cheapest is not None:
                        mandatory.append((cheapest, gain))
                segment_bound = avoid_sum + _fractional_upper(mandatory, rem[segment])
                if segment_bound < remaining_sum:
                    remaining_sum = segment_bound
                    if profit_so_far + remaining_sum <= best_profit:
                        return

        offset, index, feasible = active[0]
        next_position = offset + 1
        next_forbidden = forbidden | adjacency[index]
        for opt in feasible:
            for segment in range(opt[0], opt[1]):
                rem[segment] -= opt[2]
            chosen_stack.append((index, opt))
            dfs(next_position, profit_so_far + profits[index], next_forbidden)
            chosen_stack.pop()
            for segment in range(opt[0], opt[1]):
                rem[segment] += opt[2]
        dfs(next_position, profit_so_far, forbidden)

    dfs(0, 0, 0)
    return best_profit, best_choice


def _optimize(existing, candidates, capacities, edges):
    count = len(candidates)
    if count == 0:
        return [], 0
    by_id = {cand["request_id"]: index for index, cand in enumerate(candidates)}

    resource_coords = {}
    feasible_by_candidate = []
    for cand in candidates:
        kept = []
        for opt in cand["options"]:
            resource = opt["resource"]
            start, end, quantity = opt["start"], opt["end"], opt["quantity"]
            if peak_occupancy(existing, resource, start, end) + quantity > capacities[resource]:
                continue
            kept.append(opt)
            resource_coords.setdefault(resource, set()).update((start, end))
        feasible_by_candidate.append(kept)
    referenced = set(resource_coords)
    for record in existing:
        if record.get("status") != "confirmed":
            continue
        if record.get("resource") in referenced:
            resource_coords[record["resource"]].update((record["start"], record["end"]))

    segment_rem = []
    offset_by_resource = {}
    index_by_resource = {}
    for resource in sorted(resource_coords):
        coords = sorted(resource_coords[resource])
        offset_by_resource[resource] = len(segment_rem)
        coordinate_index = {value: index for index, value in enumerate(coords)}
        index_by_resource[resource] = coordinate_index
        capacity = capacities[resource]
        records = [
            (record["start"], record["end"], record["quantity"])
            for record in existing
            if record.get("status") == "confirmed" and record.get("resource") == resource
        ]
        for position in range(len(coords) - 1):
            left = coords[position]
            base = 0
            for record_start, record_end, record_quantity in records:
                if record_start <= left < record_end:
                    base += record_quantity
            segment_rem.append(capacity - base)

    active_candidates = []
    for index, cand in enumerate(candidates):
        option_tuples = []
        for opt in feasible_by_candidate[index]:
            resource = opt["resource"]
            coordinate_index = index_by_resource[resource]
            base = offset_by_resource[resource]
            a = base + coordinate_index[opt["start"]]
            b = base + coordinate_index[opt["end"]]
            option_tuples.append((a, b, opt["quantity"], resource, opt["start"], opt["end"]))
        option_tuples = _dominated(option_tuples)
        if option_tuples:
            option_tuples.sort(key=lambda item: ((item[1] - item[0]) * item[2], item[0], item[1], item[2]))
            active_candidates.append((index, cand, option_tuples))

    total_active = len(active_candidates)
    if total_active == 0:
        return [], 0

    ids = [entry[1]["request_id"] for entry in active_candidates]
    profits = [entry[1]["profit"] for entry in active_candidates]
    options = [entry[2] for entry in active_candidates]
    adjacency = [0] * total_active
    for left_id, right_id in edges:
        left_index = None
        right_index = None
        for position, name in enumerate(ids):
            if name == left_id:
                left_index = position
            elif name == right_id:
                right_index = position
        if left_index is not None and right_index is not None:
            adjacency[left_index] |= 1 << right_index
            adjacency[right_index] |= 1 << left_index

    dsu = _DSU(total_active)
    first_by_segment = {}
    for position in range(total_active):
        for opt in options[position]:
            for segment in range(opt[0], opt[1]):
                owner = first_by_segment.get(segment)
                if owner is None:
                    first_by_segment[segment] = position
                else:
                    dsu.union(position, owner)
    for position in range(total_active):
        mask = adjacency[position]
        while mask:
            low = mask & -mask
            other = low.bit_length() - 1
            dsu.union(position, other)
            mask ^= low

    groups = {}
    for position in range(total_active):
        groups.setdefault(dsu.find(position), []).append(position)

    selected = []
    total_profit = 0
    for root in sorted(groups):
        component = groups[root]
        order = sorted(
            component,
            key=lambda i: (-profits[i], -bin(adjacency[i]).count("1"), ids[i]),
        )
        component_has_conflicts = any(
            adjacency[index] & sum(1 << other for other in component) for index in component
        )
        profit, choice = _solve_component(
            order, active_candidates, options, profits, adjacency, segment_rem,
            ids, component_has_conflicts,
        )
        total_profit += profit
        selected.extend(choice)

    records = []
    for position, opt in selected:
        cand = active_candidates[position][1]
        record = {
            "request_id": cand["request_id"],
            "resource": opt[3],
            "start": opt[4],
            "end": opt[5],
            "quantity": opt[2],
            "status": "confirmed",
        }
        records.append(record)
    records.sort(key=lambda record: record["request_id"])
    return records, int(total_profit)


def plan(existing, candidates, capacities, conflicts=None):
    normalized, edges = _validate(existing, candidates, capacities, conflicts)
    return _optimize(existing, normalized, capacities, edges)
'''

FILES = {
    "intervals.py": INTERVALS,
    "availability.py": AVAILABILITY,
    "reservation.py": RESERVATION,
    "planner.py": PLANNER,
}


def main():
    workspace = Path(sys.argv[1])
    for name, text in FILES.items():
        (workspace / name).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
