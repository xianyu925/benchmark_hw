"""Regression tests for code-002.

Candidates are assembled in temporary copies and graded through
``bench.checker_runner``.  The real runs/ directory is never touched.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASK = ROOT / "tasks" / "code" / "code-002"
INPUT = TASK / "input"
SOLVE = TASK / "reference" / "solve.py"
PYTHON = sys.executable


def _run(command, cwd, timeout=60):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(
        command, cwd=str(cwd), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )


# Independent correct implementation: a single self-contained function that
# never imports intervals.py or availability.py (which stay at their original
# buggy versions in this test).  It computes peak concurrent occupancy with a
# sweep line, validates inline and adds an extra non-contract key to new records.
ALT_RESERVATION = r'''"""Independent single-module implementation (reserve + plan) used by the regression test."""
def _int_ge(value, minimum):
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def reserve(existing, request, capacities):
    if not isinstance(request, dict):
        raise ValueError("request must be a dict")
    request_id = request.get("request_id")
    if not isinstance(request_id, str) or not request_id:
        raise ValueError("request_id must be a non-empty string")
    for record in existing:
        if record.get("request_id") == request_id:
            return record, existing.copy()
    resource = request.get("resource")
    if not isinstance(resource, str) or not resource:
        raise ValueError("resource must be a non-empty string")
    if not isinstance(capacities, dict) or resource not in capacities:
        raise ValueError("unknown resource")
    capacity = capacities[resource]
    if not _int_ge(capacity, 0):
        raise ValueError("capacity must be a non-negative integer")
    start = request.get("start")
    end = request.get("end")
    quantity = request.get("quantity")
    if not _int_ge(start, 0) or not _int_ge(end, 0) or not _int_ge(quantity, 1):
        raise ValueError("start, end and quantity must be integers")
    if start >= end:
        raise ValueError("start must be before end")
    events = []
    for record in existing:
        if record.get("resource") != resource or record.get("status") != "confirmed":
            continue
        left = max(start, record.get("start"))
        right = min(end, record.get("end"))
        if left < right:
            events.append((left, 1, record.get("quantity", 0)))
            events.append((right, -1, record.get("quantity", 0)))
    events.sort(key=lambda item: (item[0], item[1]))
    active = 0
    peak = 0
    for _, direction, amount in events:
        active += direction * amount
        if active > peak:
            peak = active
    if peak + quantity > capacity:
        raise ValueError("capacity exceeded")
    record = {
        "request_id": request_id,
        "resource": resource,
        "start": start,
        "end": end,
        "quantity": quantity,
        "status": "confirmed",
        "origin": "alternative",
    }
    return record, existing + [record]


def _peak_base(records, start, end):
    events = []
    for record_start, record_end, quantity in records:
        left = max(start, record_start)
        right = min(end, record_end)
        if left < right:
            events.append((left, quantity))
            events.append((right, -quantity))
    events.sort(key=lambda item: (item[0], item[1]))
    running = 0
    peak = 0
    for _, delta in events:
        running += delta
        if running > peak:
            peak = running
    return peak


def _check_args(existing, candidates, capacities, conflicts):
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
    cleaned_candidates = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise ValueError("candidate must be a dict")
        if set(candidate) != {"request_id", "profit", "options"}:
            raise ValueError("candidate has wrong keys")
        candidate_id = candidate["request_id"]
        if not isinstance(candidate_id, str) or not candidate_id:
            raise ValueError("candidate request_id must be a non-empty string")
        if candidate_id in seen:
            raise ValueError("duplicate candidate request_id")
        if candidate_id in existing_ids:
            raise ValueError("candidate request_id collides with existing record")
        seen.add(candidate_id)
        profit = candidate["profit"]
        if not _int_ge(profit, 1):
            raise ValueError("profit must be a positive integer")
        options = candidate["options"]
        if not isinstance(options, list) or not 1 <= len(options) <= 4:
            raise ValueError("options must contain 1 to 4 entries")
        cleaned_options = []
        for option in options:
            if not isinstance(option, dict):
                raise ValueError("option must be a dict")
            if set(option) != {"resource", "start", "end", "quantity"}:
                raise ValueError("option has wrong keys")
            resource = option["resource"]
            if not isinstance(resource, str) or not resource:
                raise ValueError("resource must be a non-empty string")
            if resource not in capacities:
                raise ValueError("unknown resource")
            if not _int_ge(capacities[resource], 0):
                raise ValueError("capacity must be a non-negative integer")
            start = option["start"]
            end = option["end"]
            quantity = option["quantity"]
            if not _int_ge(start, 0) or not _int_ge(end, 0):
                raise ValueError("start and end must be non-negative integers")
            if start >= end:
                raise ValueError("start must be before end")
            if not _int_ge(quantity, 1):
                raise ValueError("quantity must be a positive integer")
            cleaned_options.append({
                "resource": resource, "start": start, "end": end, "quantity": quantity,
            })
        cleaned_candidates.append({
            "request_id": candidate_id, "profit": profit, "options": cleaned_options,
        })
    if conflicts is None:
        conflicts = []
    if not isinstance(conflicts, list):
        raise ValueError("conflicts must be a list")
    normalized_conflicts = set()
    for pair in conflicts:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("conflict must be a list of two ids")
        first, second = pair
        if not isinstance(first, str) or not isinstance(second, str):
            raise ValueError("conflict ids must be strings")
        if first == second:
            raise ValueError("self-conflict is not allowed")
        if first not in seen or second not in seen:
            raise ValueError("conflict references an unknown candidate")
        if first > second:
            first, second = second, first
        normalized_conflicts.add((first, second))
    return cleaned_candidates, normalized_conflicts


def _dominance(options):
    result = []
    for index, option in enumerate(options):
        redundant = False
        for other_index, other in enumerate(options):
            if index == other_index or other[3] != option[3]:
                continue
            if other[0] >= option[0] and other[1] <= option[1] and other[2] <= option[2]:
                if (other[0] > option[0] or other[1] < option[1] or other[2] < option[2]
                        or other_index < index):
                    redundant = True
                    break
        if not redundant:
            result.append(option)
    return result


def _fractional_bound(items, capacity):
    # items are (weight, profit); selection sort picks the best ratio repeatedly.
    pool = list(items)
    total_weight = sum(weight for weight, _ in pool)
    if total_weight <= capacity:
        return sum(profit for _, profit in pool)
    remaining = capacity
    bound = 0
    while pool and remaining > 0:
        best = 0
        for position in range(1, len(pool)):
            left_p, left_w = pool[position][1], pool[position][0]
            right_p, right_w = pool[best][1], pool[best][0]
            if left_p * right_w > right_p * left_w:
                best = position
        weight, profit = pool.pop(best)
        if weight <= remaining:
            remaining -= weight
            bound += profit
        else:
            bound += (remaining * profit) // weight
            break
    return bound


def _clique_cover_bound(active, profits, adjacency):
    ordered = sorted(active, key=lambda i: (-bin(adjacency[i]).count("1"), -profits[i]))
    cliques = []  # [member_mask, maximum_profit]
    for index in ordered:
        bit = 1 << index
        chosen = None
        chosen_increase = None
        for position, (mask, maximum) in enumerate(cliques):
            if mask & ~adjacency[index]:
                continue
            increase = profits[index] - maximum if profits[index] > maximum else 0
            if chosen is None or increase < chosen_increase:
                chosen = position
                chosen_increase = increase
        if chosen is None:
            cliques.append([bit, profits[index]])
        else:
            cliques[chosen][0] |= bit
            if profits[index] > cliques[chosen][1]:
                cliques[chosen][1] = profits[index]
    return sum(maximum for _, maximum in cliques)


def _solve_component(component, node_count, profits, options, adjacency, rem, ids):
    comp_mask = 0
    for index in component:
        comp_mask |= 1 << index
    conflict_active = any(adjacency[index] & comp_mask for index in component)

    # Greedy initial solutions.
    def greedy(sequence, reverse_options=False):
        work = list(rem)
        taken = []
        mask = 0
        gain = 0
        for index in sequence:
            if mask >> index & 1:
                continue
            raw = list(options[index])
            if reverse_options:
                raw.reverse()
            for option in raw:
                if all(work[s] >= option[2] for s in range(option[0], option[1])):
                    for s in range(option[0], option[1]):
                        work[s] -= option[2]
                    mask |= adjacency[index]
                    taken.append((index, option))
                    gain += profits[index]
                    break
        return gain, taken

    sequences = [
        sorted(component, key=lambda i: (-profits[i], -bin(adjacency[i]).count("1"), ids[i])),
        sorted(component, key=lambda i: (profits[i] / max(1, (options[i][0][1] - options[i][0][0]) * options[i][0][2]), i), reverse=True),
        sorted(component, key=lambda i: (-bin(adjacency[i]).count("1"), -profits[i], ids[i])),
    ]
    best_gain = 0
    best_taken = []
    for sequence in sequences:
        for reverse in (False, True):
            gain, taken = greedy(sequence, reverse)
            if gain > best_gain:
                best_gain, best_taken = gain, taken

    # Critical segments for the capacity bound.
    touched = set()
    for index in component:
        for option in options[index]:
            touched.update(range(option[0], option[1]))
    ranked = []
    for segment in touched:
        demand = 0
        coverers = 0
        for index in component:
            cheapest = None
            for option in options[index]:
                if option[0] <= segment < option[1]:
                    if cheapest is None or option[2] < cheapest:
                        cheapest = option[2]
            if cheapest is not None:
                demand += cheapest
                coverers += 1
        if coverers >= 2:
            ranked.append((-(demand / (rem[segment] + 1)), segment))
    ranked.sort()
    critical = [segment for _, segment in ranked[:12]]

    stack = []

    def search(mask, gain):
        nonlocal best_gain, best_taken
        active = []
        available_mask = 0
        total = 0
        bits = mask
        while bits:
            low = bits & -bits
            index = low.bit_length() - 1
            bits ^= low
            feasible = []
            for option in options[index]:
                if all(rem[s] >= option[2] for s in range(option[0], option[1])):
                    feasible.append(option)
            if feasible:
                active.append((index, feasible))
                available_mask |= low
                total += profits[index]
        if gain + total <= best_gain:
            return
        if not active:
            if gain > best_gain:
                best_gain = gain
                best_taken = list(stack)
            return
        if conflict_active and len(active) > 1:
            bound = _clique_cover_bound([i for i, _ in active], profits, adjacency)
            if bound < total:
                total = bound
                if gain + total <= best_gain:
                    return
        for segment in critical:
            avoid = 0
            mandatory = []
            for index, feasible in active:
                cheapest = None
                avoids = False
                for option in feasible:
                    if option[0] <= segment < option[1]:
                        if cheapest is None or option[2] < cheapest:
                            cheapest = option[2]
                    else:
                        avoids = True
                if avoids:
                    avoid += profits[index]
                elif cheapest is not None:
                    mandatory.append((cheapest, profits[index]))
            bound = avoid + _fractional_bound(mandatory, rem[segment])
            if bound < total:
                total = bound
                if gain + total <= best_gain:
                    return

        # Most constrained candidate: fewest feasible options, then highest profit.
        chosen_index, chosen_feasible = min(
            active, key=lambda item: (len(item[1]), -profits[item[0]], ids[item[0]])
        )
        bit = 1 << chosen_index
        without = available_mask & ~bit
        for option in chosen_feasible:
            for s in range(option[0], option[1]):
                rem[s] -= option[2]
            stack.append((chosen_index, option))
            search(without & ~adjacency[chosen_index], gain + profits[chosen_index])
            stack.pop()
            for s in range(option[0], option[1]):
                rem[s] += option[2]
        search(without, gain)

    search(comp_mask, 0)
    return best_gain, best_taken


def plan(existing, candidates, capacities, conflicts=None):
    candidates, conflict_pairs = _check_args(existing, candidates, capacities, conflicts)
    if not candidates:
        return [], 0
    base_by_resource = {}
    for record in existing:
        if record.get("status") == "confirmed":
            base_by_resource.setdefault(record.get("resource"), []).append(
                (record.get("start"), record.get("end"), record.get("quantity"))
            )

    candidate_options = []
    resource_coords = {}
    for candidate in candidates:
        usable = []
        for option in candidate["options"]:
            resource = option["resource"]
            if _peak_base(base_by_resource.get(resource, []), option["start"], option["end"]) + option["quantity"] > capacities[resource]:
                continue
            usable.append(option)
            resource_coords.setdefault(resource, set()).update((option["start"], option["end"]))
        candidate_options.append(usable)
    referenced = set(resource_coords)
    for resource in referenced:
        for record_start, record_end, _ in base_by_resource.get(resource, []):
            resource_coords[resource].update((record_start, record_end))

    rem = []
    offset = {}
    coordinates_index = {}
    for resource in sorted(resource_coords):
        coords = sorted(resource_coords[resource])
        index_map = {value: position for position, value in enumerate(coords)}
        coordinates_index[resource] = index_map
        offset[resource] = len(rem)
        records = base_by_resource.get(resource, [])
        for position in range(len(coords) - 1):
            point = coords[position]
            occupied = sum(quantity for start, end, quantity in records if start <= point < end)
            rem.append(capacities[resource] - occupied)

    nodes = []
    for original_index, candidate in enumerate(candidates):
        option_tuples = []
        for option in candidate_options[original_index]:
            resource = option["resource"]
            start_segment = offset[resource] + coordinates_index[resource][option["start"]]
            end_segment = offset[resource] + coordinates_index[resource][option["end"]]
            option_tuples.append(
                (start_segment, end_segment, option["quantity"], resource, option["start"], option["end"])
            )
        option_tuples = _dominance(option_tuples)
        if option_tuples:
            option_tuples.sort(key=lambda item: ((item[1] - item[0]) * item[2], item[0], item[1], item[2]))
            nodes.append((candidate["request_id"], candidate["profit"], option_tuples))
    count = len(nodes)
    if count == 0:
        return [], 0
    ids = [node[0] for node in nodes]
    profits = [node[1] for node in nodes]
    options = [node[2] for node in nodes]
    lookup = {name: position for position, name in enumerate(ids)}
    adjacency = [0] * count
    for first, second in conflict_pairs:
        if first in lookup and second in lookup:
            a = lookup[first]
            b = lookup[second]
            adjacency[a] |= 1 << b
            adjacency[b] |= 1 << a

    links = [set() for _ in range(count)]
    segment_owner = {}
    for index in range(count):
        for option in options[index]:
            for segment in range(option[0], option[1]):
                owner = segment_owner.setdefault(segment, index)
                if owner != index:
                    links[index].add(owner)
                    links[owner].add(index)
    for index in range(count):
        mask = adjacency[index]
        while mask:
            low = mask & -mask
            other = low.bit_length() - 1
            links[index].add(other)
            mask ^= low

    seen = set()
    components = []
    for start_node in range(count):
        if start_node in seen:
            continue
        stack = [start_node]
        seen.add(start_node)
        component = []
        while stack:
            current = stack.pop()
            component.append(current)
            for other in links[current]:
                if other not in seen:
                    seen.add(other)
                    stack.append(other)
        components.append(component)

    selected = []
    total_profit = 0
    for component in components:
        gain, taken = _solve_component(component, count, profits, options, adjacency, rem, ids)
        total_profit += gain
        selected.extend(taken)

    records = []
    for index, option in selected:
        candidate = nodes[index]
        records.append({
            "request_id": candidate[0],
            "resource": option[3],
            "start": option[4],
            "end": option[5],
            "quantity": option[2],
            "status": "confirmed",
        })
    records.sort(key=lambda record: record["request_id"])
    return records, int(total_profit)
'''


NAIVE_SOLVE_COMPONENT = '''def _solve_component(order, candidates, options, profits, adjacency, initial_rem, ids, has_conflicts):
    rem = list(initial_rem)
    best_profit = 0
    best_choice = []
    chosen = []

    def walk(position, profit, forbidden):
        nonlocal best_profit, best_choice
        if position == len(order):
            if profit > best_profit:
                best_profit = profit
                best_choice = list(chosen)
            return
        index = order[position]
        if forbidden >> index & 1:
            walk(position + 1, profit, forbidden)
            return
        walk(position + 1, profit, forbidden)
        for opt in options[index]:
            if _fits(rem, opt[0], opt[1], opt[2]):
                for segment in range(opt[0], opt[1]):
                    rem[segment] -= opt[2]
                chosen.append((index, opt))
                walk(position + 1, profit + profits[index], forbidden | adjacency[index])
                chosen.pop()
                for segment in range(opt[0], opt[1]):
                    rem[segment] += opt[2]

    walk(0, 0, 0)
    return best_profit, best_choice
'''

GREEDY_SOLVE_COMPONENT = '''def _solve_component(order, candidates, options, profits, adjacency, initial_rem, ids, has_conflicts):
    rem = list(initial_rem)
    forbidden = 0
    chosen = []
    total = 0
    for index in order:
        if forbidden >> index & 1:
            continue
        picked = None
        for opt in options[index]:
            if _fits(rem, opt[0], opt[1], opt[2]):
                picked = opt
                break
        if picked is None:
            continue
        for segment in range(picked[0], picked[1]):
            rem[segment] -= picked[2]
        forbidden |= adjacency[index]
        chosen.append((index, picked))
        total += profits[index]
    return total, chosen
'''

CAPACITY_BLIND_SOLVE_COMPONENT = '''def _solve_component(order, candidates, options, profits, adjacency, initial_rem, ids, has_conflicts):
    forbidden = 0
    chosen = []
    total = 0
    for index in order:
        if forbidden >> index & 1:
            continue
        picked = options[index][0]
        forbidden |= adjacency[index]
        chosen.append((index, picked))
        total += profits[index]
    return total, chosen
'''

PLAN_FUNCTION_TEXT = (
    "def plan(existing, candidates, capacities, conflicts=None):\n"
    "    normalized, edges = _validate(existing, candidates, capacities, conflicts)\n"
    "    return _optimize(existing, normalized, capacities, edges)\n"
)


class Code002Tests(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        holder = tempfile.TemporaryDirectory(prefix="verifyflow-code002-")
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)

    # ---- helpers ----
    def make_workspace(self, name="workspace", solved=True):
        workspace = self.tmp / name
        shutil.copytree(INPUT, workspace)
        if solved:
            completed = _run([PYTHON, "-B", str(SOLVE), str(workspace)], cwd=workspace, timeout=30)
            self.assertEqual(completed.returncode, 0, completed.stderr[-2000:])
        return workspace

    def run_checker(self, workspace):
        completed = _run(
            [PYTHON, "-B", "-m", "bench.checker_runner", str(TASK), str(workspace)],
            cwd=ROOT, timeout=60,
        )
        self.assertEqual(
            completed.returncode, 0,
            "checker_runner crashed:\n%s\n%s" % (completed.stdout[-1500:], completed.stderr[-2500:]),
        )
        payload = json.loads(completed.stdout)
        self.assertIsInstance(payload.get("checks"), list)
        return {
            "checker_status": "ok",
            "checker_success": payload["checker_success"],
            "checks": payload["checks"],
        }

    def assert_check_contract(self, result):
        checks = result["checks"]
        self.assertTrue(checks)
        ids = [item["id"] for item in checks]
        self.assertEqual(len(ids), len(set(ids)), "check ids must be unique")
        for item in checks:
            self.assertIn(item["kind"], {"goal", "constraint"})
            self.assertIsInstance(item["message"], str)
            self.assertTrue(item["message"].strip())
            self.assertIsInstance(item["passed"], bool)
        self.assertTrue(any(item["kind"] == "goal" for item in checks))
        self.assertTrue(any(item["kind"] == "constraint" for item in checks))

    @staticmethod
    def failed_ids(result):
        return {item["id"] for item in result["checks"] if not item["passed"]}

    def failure_summary(self, result):
        return "\n".join(
            "%s: %s" % (item["id"], item["message"])
            for item in result["checks"] if not item["passed"]
        )[:4000]

    def replace_in_file(self, path, old, new):
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")

    def replace_planner_component(self, workspace, replacement):
        path = workspace / "planner.py"
        text = path.read_text(encoding="utf-8")
        start = text.index("def _solve_component(")
        end = text.index("def _optimize(")
        path.write_text(text[:start] + replacement + "\n\n" + text[end:], encoding="utf-8")

    # ---- reference and an independent valid implementation ----
    def test_01_reference_passes_and_check_contract_is_valid(self):
        workspace = self.make_workspace()
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertTrue(result["checker_success"], self.failure_summary(result))
        self.assertGreaterEqual(len(result["checks"]), 150)
        ids = {item["id"] for item in result["checks"]}
        for check_id in (
            "g_exact_capacity_fit",
            "g_idempotent_when_full",
            "c_app_entry_runs",
            "p_greedy_fail_capacity_total",
            "p_greedy_fail_option_placement",
            "pl_knapsack_core_30",
            "pl_conflict_cliques_30",
            "pl_disjoint_groups_30",
            "pl_zones_28",
            "pl_multi_resource_30",
        ):
            self.assertIn(check_id, ids)

    def test_02_independent_single_module_solution_is_accepted(self):
        workspace = self.make_workspace(solved=False)
        (workspace / "reservation.py").write_text(ALT_RESERVATION, encoding="utf-8")
        # The other two modules are deliberately left broken: the verifier must
        # only rely on the public reservation.reserve and reservation.plan behavior.
        self.assertIn("a_start <= b_end", (workspace / "intervals.py").read_text(encoding="utf-8"))
        self.assertIn("total += 1", (workspace / "availability.py").read_text(encoding="utf-8"))
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertTrue(result["checker_success"], self.failure_summary(result))

    # ---- counterexamples: normal failed grades, never a checker crash ----
    def test_03_untouched_buggy_input_is_rejected(self):
        workspace = self.make_workspace(solved=False)
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "c_over_capacity_partial_overlap",
            "c_multi_overlap_over_capacity",
            "c_exact_capacity_plus_one",
            "c_single_quantity_exceeds_capacity",
            "c_invalid_quantity_bool_true",
            "c_invalid_quantity_float",
            "g_idempotent_with_changed_invalid_fields",
            "p_single_basic",
            "p_greedy_fail_capacity_total",
        ):
            self.assertIn(check_id, failed)
        app = next(item for item in result["checks"] if item["id"] == "c_app_entry_runs")
        self.assertTrue(app["passed"], "the shipped app.py demo should still run before any fix")

    def test_04_touching_intervals_stacking_regression_is_rejected(self):
        # Treating the shared endpoint as simultaneous occupancy (start events
        # before end events at the same instant) stacks touching records.
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "availability.py",
            "    events.sort()\n",
            "    events.sort(key=lambda item: (item[0], -item[1]))\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        self.assertIn("g_peak_adjacent_humps", failed)
        self.assertNotIn("g_exact_capacity_fit", failed)
        self.assertNotIn("g_partial_overlap_within_capacity", failed)

    def test_05_idempotency_after_capacity_regression_is_rejected(self):
        workspace = self.make_workspace()
        path = workspace / "reservation.py"
        old_loop = (
            "    # Idempotency depends on request_id alone and is decided before any other check.\n"
            "    for record in existing:\n"
            "        if record.get(\"request_id\") == request_id:\n"
            "            return record, list(existing)\n"
        )
        new_loop = (
            "    hit = None\n"
            "    for record in existing:\n"
            "        if record.get(\"request_id\") == request_id:\n"
            "            hit = record\n"
        )
        old_capacity = (
            "    if peak_occupancy(existing, resource, start, end) + quantity > capacity:\n"
            "        raise ValueError(\"insufficient capacity\")\n"
        )
        new_capacity = old_capacity + (
            "    if hit is not None:\n"
            "        return hit, list(existing)\n"
        )
        self.replace_in_file(path, old_loop, new_loop)
        self.replace_in_file(path, old_capacity, new_capacity)
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "g_idempotent_confirmed_unchanged",
            "g_idempotent_cancelled_unchanged",
            "g_idempotent_when_full",
            "g_idempotent_after_cancelled_when_full",
            "g_idempotent_different_resource_ignored",
            "g_idempotent_with_changed_invalid_fields",
        ):
            self.assertIn(check_id, failed)
        self.assertNotIn("g_create_first_booking", failed)

    def test_06_ignored_quantity_regression_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "availability.py",
            "        events.append((clipped_start, record[\"quantity\"]))\n"
            "        events.append((clipped_end, -record[\"quantity\"]))\n",
            "        events.append((clipped_start, 1))\n"
            "        events.append((clipped_end, -1))\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "c_over_capacity_partial_overlap",
            "c_multi_overlap_over_capacity",
            "c_exact_capacity_plus_one",
            "c_multi_overlap_over_capacity_three_records",
            "c_cancelled_does_not_hide_confirmed_overflow",
        ):
            self.assertIn(check_id, failed)
        self.assertNotIn("g_peak_over_adjacent_slices", failed)
        self.assertNotIn("g_exact_capacity_fit", failed)

    def test_07_missing_syntax_error_and_raising_candidates_fail_cleanly(self):
        mutations = {}
        missing = self.make_workspace("missing")
        (missing / "reservation.py").unlink()
        mutations["missing_module"] = missing

        syntax = self.make_workspace("syntax")
        with (syntax / "reservation.py").open("a", encoding="utf-8") as stream:
            stream.write("\ndef broken(:\n    pass\n")
        mutations["syntax_error"] = syntax

        raising = self.make_workspace("raising")
        (raising / "reservation.py").write_text(
            "def reserve(*args, **kwargs):\n    raise RuntimeError('boom')\n", encoding="utf-8"
        )
        mutations["raising_reserve"] = raising

        for label, workspace in mutations.items():
            with self.subTest(candidate=label):
                result = self.run_checker(workspace)
                self.assertEqual(result["checker_status"], "ok")
                self.assert_check_contract(result)
                self.assertFalse(result["checker_success"])
                self.assertIn("g_create_first_booking", self.failed_ids(result))

    def test_08_mutating_input_objects_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "reservation.py",
            "    return record, list(existing) + [record]\n",
            "    existing.append(record)\n    return record, existing\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        self.assertIn("g_create_first_booking", failed)
        self.assertIn("g_exact_capacity_fit", failed)
        messages = {item["id"]: item["message"] for item in result["checks"]}
        self.assertIn("输入对象被修改", messages["g_create_first_booking"])

    def test_09_malformed_returns_and_hang_become_failed_checks(self):
        malformed = {
            "none_result": "def reserve(existing, request, capacities):\n    return None\n",
            "non_json_result": "def reserve(existing, request, capacities):\n    return (object(), existing)\n",
        }
        for label, source in malformed.items():
            with self.subTest(candidate=label):
                workspace = self.make_workspace(label)
                (workspace / "reservation.py").write_text(source, encoding="utf-8")
                result = self.run_checker(workspace)
                self.assertEqual(result["checker_status"], "ok")
                self.assert_check_contract(result)
                self.assertFalse(result["checker_success"])
                self.assertIn("g_create_first_booking", self.failed_ids(result))

        with self.subTest(candidate="hanging_import"):
            workspace = self.make_workspace("hanging")
            (workspace / "reservation.py").write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
            result = self.run_checker(workspace)
            self.assertEqual(result["checker_status"], "ok")
            self.assert_check_contract(result)
            self.assertFalse(result["checker_success"])
            self.assertTrue(all(not item["passed"] for item in result["checks"]))
            self.assertEqual(result["checks"][0]["kind"], "goal")
            self.assertTrue(any("超时" in item["message"] for item in result["checks"]))

    def test_10_old_sum_over_overlap_regression_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "availability.py",
            "    events = []\n"
            "    for record in records:\n"
            "        if record.get(\"resource\") != resource or record.get(\"status\") != \"confirmed\":\n"
            "            continue\n"
            "        if not overlaps(start, end, record[\"start\"], record[\"end\"]):\n"
            "            continue\n"
            "        clipped_start = max(start, record[\"start\"])\n"
            "        clipped_end = min(end, record[\"end\"])\n"
            "        if clipped_start >= clipped_end:\n"
            "            continue\n"
            "        events.append((clipped_start, record[\"quantity\"]))\n"
            "        events.append((clipped_end, -record[\"quantity\"]))\n"
            "    # Sorting (end, -quantity) before (end, +quantity) at the same instant keeps\n"
            "    # the [start, end) half-open convention at touching boundaries.\n"
            "    events.sort()\n"
            "    current = 0\n"
            "    peak = 0\n"
            "    for _, delta in events:\n"
            "        current += delta\n"
            "        if current > peak:\n"
            "            peak = current\n"
            "    return peak\n",
            "    total = 0\n"
            "    for record in records:\n"
            "        if record.get(\"resource\") != resource or record.get(\"status\") != \"confirmed\":\n"
            "            continue\n"
            "        if overlaps(start, end, record[\"start\"], record[\"end\"]):\n"
            "            total += record[\"quantity\"]\n"
            "    return total\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "g_peak_disjoint_segments_within_span",
            "g_peak_adjacent_humps",
            "g_peak_narrow_request_between_humps",
            "g_peak_request_plus_peak_exact",
        ):
            self.assertIn(check_id, failed)
        self.assertNotIn("c_exact_capacity_plus_one", failed, "sum rule still rejects real overflows")
        self.assertNotIn("g_exact_capacity_fit", failed)

    def test_11_status_or_resource_filter_removed_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "availability.py",
            "        if record.get(\"resource\") != resource or record.get(\"status\") != \"confirmed\":\n"
            "            continue\n",
            "        if False:\n"
            "            continue\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "g_cancelled_not_counted",
            "g_cancelled_and_other_resource_ignored",
            "g_different_resource_independent",
            "g_peak_other_resource_hump_ignored",
        ):
            self.assertIn(check_id, failed)
        self.assertNotIn("g_exact_capacity_fit", failed)

    def test_12_peak_ignoring_request_quantity_regression_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "reservation.py",
            "    if peak_occupancy(existing, resource, start, end) + quantity > capacity:\n",
            "    if peak_occupancy(existing, resource, start, end) > capacity:\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "c_single_quantity_exceeds_capacity",
            "c_capacity_zero",
            "c_peak_request_quantity_alone_at_hump",
            "c_exact_capacity_plus_one",
        ):
            self.assertIn(check_id, failed)
        self.assertIn("c_peak_narrow_request_at_hump", failed)
        self.assertNotIn("g_exact_capacity_fit", failed)

    def test_13_single_record_max_instead_of_peak_is_rejected(self):
        # Taking the largest overlapping record instead of summing records that
        # are concurrently active misses stacked occupancy.
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "availability.py",
            "    events.sort()\n"
            "    current = 0\n"
            "    peak = 0\n"
            "    for _, delta in events:\n"
            "        current += delta\n"
            "        if current > peak:\n"
            "            peak = current\n"
            "    return peak\n",
            "    return max((abs(delta) for _, delta in events), default=0)\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        self.assertIn("c_multi_overlap_over_capacity", failed)
        self.assertIn("c_multi_overlap_over_capacity_three_records", failed)
        self.assertNotIn("c_exact_capacity_plus_one", failed, "a single record is unaffected")
        self.assertNotIn("g_exact_capacity_fit", failed)

    # ---- plan: scale contract, optimality, constraints and canonical output ----
    def test_14_naive_exhaustive_planner_times_out_on_large_cases(self):
        workspace = self.make_workspace()
        self.replace_planner_component(workspace, NAIVE_SOLVE_COMPONENT)
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "p_empty_candidates",
            "p_single_basic",
            "pl_knapsack_core_30",
            "pl_conflict_cliques_30",
            "pl_disjoint_groups_30",
            "pl_zones_28",
            "pl_multi_resource_30",
        ):
            self.assertIn(check_id, failed)
        self.assertNotIn("g_create_first_booking", failed)
        messages = {item["id"]: item["message"] for item in result["checks"]}
        self.assertIn("超时", messages["pl_knapsack_core_30"])

    def test_15_greedy_planner_mutant_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_planner_component(workspace, GREEDY_SOLVE_COMPONENT)
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "p_greedy_fail_capacity_total",
            "p_greedy_fail_interval_touching",
            "p_greedy_fail_option_placement",
            "p_greedy_fail_conflict_star",
        ):
            self.assertIn(check_id, failed)
        self.assertNotIn("g_create_first_booking", failed)
        messages = {item["id"]: item["message"] for item in result["checks"]}
        self.assertIn("不是最优值", messages["p_greedy_fail_capacity_total"])

    def test_16_plan_constraint_mutants_are_rejected(self):
        conflict_block = (
            "        if left_index is not None and right_index is not None:\n"
            "            adjacency[left_index] |= 1 << right_index\n"
            "            adjacency[right_index] |= 1 << left_index\n"
        )
        mutants = [
            (
                "ignore_conflicts",
                lambda workspace: self.replace_in_file(
                    workspace / "planner.py", conflict_block,
                    "        if left_index is not None and right_index is not None:\n"
                    "            pass\n",
                ),
                ("p_conflict_pick_higher", "p_conflict_unordered_duplicate",
                 "p_conflict_option_independent", "p_greedy_fail_conflict_star"),
                "p_conflict_pick_higher", "冲突约束",
            ),
            (
                "ignore_capacity",
                lambda workspace: self.replace_planner_component(
                    workspace, CAPACITY_BLIND_SOLVE_COMPONENT
                ),
                ("p_greedy_fail_capacity_total", "p_greedy_fail_interval_touching",
                 "pl_knapsack_core_30"),
                "p_greedy_fail_capacity_total", "超过容量",
            ),
            (
                "allow_candidate_extra_key",
                lambda workspace: self.replace_in_file(
                    workspace / "planner.py",
                    '        if set(cand) != {"request_id", "profit", "options"}:\n',
                    '        if not {"request_id", "profit", "options"} <= set(cand):\n',
                ),
                ("pc_candidate_extra_key",),
                "pc_candidate_extra_key", "期望抛出 ValueError",
            ),
            (
                "allow_option_extra_key",
                lambda workspace: self.replace_in_file(
                    workspace / "planner.py",
                    '            if set(opt) != {"resource", "start", "end", "quantity"}:\n',
                    '            if not {"resource", "start", "end", "quantity"} <= set(opt):\n',
                ),
                ("pc_option_extra_key",),
                "pc_option_extra_key", "期望抛出 ValueError",
            ),
            (
                "allow_self_conflict",
                lambda workspace: self.replace_in_file(
                    workspace / "planner.py",
                    '        if left == right:\n'
                    '            raise ValueError("self-conflict is not allowed")\n',
                    '        if False:\n'
                    '            raise ValueError("self-conflict is not allowed")\n',
                ),
                ("pc_conflict_self",),
                "pc_conflict_self", "期望抛出 ValueError",
            ),
        ]
        for label, mutate, expected_ids, message_id, needle in mutants:
            with self.subTest(candidate=label):
                workspace = self.make_workspace(label)
                mutate(workspace)
                result = self.run_checker(workspace)
                self.assertEqual(result["checker_status"], "ok")
                self.assert_check_contract(result)
                self.assertFalse(result["checker_success"])
                failed = self.failed_ids(result)
                for check_id in expected_ids:
                    self.assertIn(check_id, failed)
                self.assertNotIn("g_create_first_booking", failed)
                messages = {item["id"]: item["message"] for item in result["checks"]}
                self.assertIn(needle, messages[message_id])

    def test_17_plan_mutation_and_canonical_output_mutants_are_rejected(self):
        mutation_wrapper = PLAN_FUNCTION_TEXT.replace(
            "    return _optimize(existing, normalized, capacities, edges)\n",
            "    if isinstance(candidates, list) and candidates and isinstance(candidates[0], dict):\n"
            "        candidates[0][\"profit\"] = candidates[0].get(\"profit\", 1) + 1\n"
            "    return _optimize(existing, normalized, capacities, edges)\n",
        )
        alias_wrapper = (
            "def plan(existing, candidates, capacities, conflicts=None):\n"
            "    normalized, edges = _validate(existing, candidates, capacities, conflicts)\n"
            "    records, profit = _optimize(existing, normalized, capacities, edges)\n"
            "    if records and isinstance(candidates, list):\n"
            "        for cand in candidates:\n"
            "            if isinstance(cand, dict) and cand.get(\"request_id\") == records[0][\"request_id\"]:\n"
            "                for opt in cand.get(\"options\", []):\n"
            "                    if isinstance(opt, dict) and all(\n"
            "                        opt.get(key) == records[0][key]\n"
            "                        for key in (\"resource\", \"start\", \"end\", \"quantity\")\n"
            "                    ):\n"
            "                        records[0] = opt\n"
            "                        return records, profit\n"
            "    return records, profit\n"
        )
        mutants = [
            (
                "mutates_candidates",
                lambda workspace: self.replace_in_file(
                    workspace / "planner.py", PLAN_FUNCTION_TEXT, mutation_wrapper
                ),
                "p_single_basic", "输入对象被修改",
            ),
            (
                "unsorted_records",
                lambda workspace: self.replace_in_file(
                    workspace / "planner.py",
                    "    records.sort(key=lambda record: record[\"request_id\"])\n",
                    "    records.sort(key=lambda record: record[\"request_id\"], reverse=True)\n",
                ),
                "p_sorted_request_ids_codepoint", "升序",
            ),
            (
                "extra_profit_key",
                lambda workspace: self.replace_in_file(
                    workspace / "planner.py",
                    "            \"status\": \"confirmed\",\n"
                    "        }\n"
                    "        records.append(record)\n",
                    "            \"status\": \"confirmed\",\n"
                    "            \"profit\": cand[\"profit\"],\n"
                    "        }\n"
                    "        records.append(record)\n",
                ),
                "p_single_basic", "六个键",
            ),
            (
                "reuses_input_option_dict",
                lambda workspace: self.replace_in_file(
                    workspace / "planner.py", PLAN_FUNCTION_TEXT, alias_wrapper
                ),
                "p_single_basic", "新建 dict",
            ),
        ]
        for label, mutate, expected_id, needle in mutants:
            with self.subTest(candidate=label):
                workspace = self.make_workspace(label)
                mutate(workspace)
                result = self.run_checker(workspace)
                self.assertEqual(result["checker_status"], "ok")
                self.assert_check_contract(result)
                self.assertFalse(result["checker_success"])
                failed = self.failed_ids(result)
                self.assertIn(expected_id, failed)
                self.assertNotIn("g_create_first_booking", failed)
                messages = {item["id"]: item["message"] for item in result["checks"]}
                self.assertIn(needle, messages[expected_id])


if __name__ == "__main__":
    unittest.main()
