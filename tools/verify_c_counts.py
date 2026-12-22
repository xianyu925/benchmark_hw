"""Independent cross-checks for the six fixed optimisation instances, without importing solve.py."""
from collections import Counter
from itertools import combinations, product
from pathlib import Path
import json, runpy

ROOT = Path(__file__).resolve().parents[1]


def schedules(s):
    # Build domains first, then eliminate incompatible pairs by forward checking.
    tasks = {t["id"]: t for t in s["tasks"]}
    domains = {}
    for key, t in tasks.items():
        lo, hi = s["availability"][t["person"]]
        blocked = s["maintenance"].get(t["equipment"], [])
        choices = []
        for room in t["rooms"]:
            for a in range(
                max(lo, t["release"]), min(hi, t["deadline"], s["horizon"]) - t["duration"] + 1
            ):
                b = a + t["duration"]
                if all(b <= x or a >= y for x, y in blocked + s["closures"].get(room, [])):
                    choices.append((a, b, room))
        domains[key] = choices

    def compatible(i, x, j, y):
        a, b, r = x
        c, d, q = y
        u, v = tasks[i], tasks[j]
        if i in v["after"] and b > c or j in u["after"] and d > a:
            return False
        if b <= c or d <= a:
            return True
        return (
            r != q
            and u["person"] != v["person"]
            and (not u["equipment"] or u["equipment"] != v["equipment"])
        )

    def fill(rest, chosen):
        if not rest:
            score = max(x[1] for x in chosen.values()), sum(
                (b - a) * s["tariff"][r] for a, b, r in chosen.values()
            )
            yield score, [dict(task_id=k, start=a, room=r) for k, (a, b, r) in chosen.items()]
            return
        i = min(rest, key=lambda k: len(rest[k]))
        for x in rest[i]:
            reduced = {
                j: [y for y in opts if compatible(i, x, j, y)] for j, opts in rest.items() if j != i
            }
            if all(reduced.values()):
                yield from fill(reduced, chosen | {i: x})

    yield from fill(domains, {})


def routes(s):
    # Open consignment set plus uncollected parcels, one layer per visit.
    points = s["stops"]
    queue = [([], dict(s["pairs"]), set(), 0, 0, 0, s["H"])]

    def distance(a, b):
        return sum(abs(u - v) for u, v in zip(a, b))

    for _ in points:
        new = []
        for path, waiting, open_set, time, load, dist, pos in queue:
            for k in sorted(waiting.keys() | open_set, reverse=True):
                p = points[k]
                travel = distance(pos, p["xy"])
                start = max(time + travel, p["window"][0])
                if start > p["window"][1] or load + p["delta"] > s["capacity"]:
                    continue
                pickups = waiting.copy()
                deliveries = open_set.copy()
                if k in pickups:
                    deliveries.add(pickups.pop(k))
                else:
                    deliveries.remove(k)
                new.append(
                    (
                        path + [dict(stop=k, start=start)],
                        pickups,
                        deliveries,
                        start + s["service"],
                        load + p["delta"],
                        dist + travel * load,
                        p["xy"],
                    )
                )
        queue = new
    for path, _, _, time, _, dist, pos in queue:
        end = time + distance(pos, s["H"])
        if end <= s["return_by"]:
            yield (end, dist), path


def rosters(s):
    # Assign unordered partners backwards, then expand their legal role permutations.
    staff = s["staff"]

    def fill(i, history):
        if i < 0:
            hours = Counter(p for pair in history for p in pair)
            if not all(s["min"] <= hours[p] <= s["max"] for p in staff):
                return
            nights = Counter(
                p for shift, pair in zip(s["shifts"], history) if shift["id"] in s["night"] for p in pair
            )
            options = [[a for a in pair if "lead" in staff[a]] for pair in history]
            for leaders in product(*options):
                score = max(nights.values()), sum(leaders.count(p) ** 2 for p in staff)
                yield score, [
                    dict(shift=t["id"], lead=a, support=next(b for b in pair if b != a))
                    for t, pair, a in zip(s["shifts"], history, leaders)
                ]
            return
        shift = s["shifts"][i]
        for a, b in combinations(staff, 2):
            if history and set(history[0]) & {a, b} or (a, b) in history:
                continue
            if shift["id"] in s["off"][a] + s["off"][b]:
                continue
            if set(shift["need"] + ["lead"]) <= set(staff[a] + staff[b]):
                yield from fill(i - 1, [(a, b)] + history)

    yield from fill(len(s["shifts"]) - 1, [])


def packs(s):
    # Enumerate legal contents per container and partition the item bitmask.
    items = list(s["items"])
    boxes = list(s["boxes"])
    masks = []
    for b in boxes:
        x = s["boxes"][b]
        options = [(0, 0)]
        for size in range(1, len(items) + 1):
            for group in combinations(items, size):
                cargo = [s["items"][i] for i in group]
                if any(sum(t[d] for t in cargo) > x["max_" + d] for d in ("weight", "volume")):
                    continue
                if not x["cold"] and any(t["cold"] for t in cargo):
                    continue
                if any((a in group) != (c in group) for a, c in s["together"]):
                    continue
                if any(a in group and c in group for a, c in s["apart"]):
                    continue
                waste = sum(t["volume"] for t in cargo if x["cold"] and not t["cold"])
                options.append((sum(1 << items.index(i) for i in group), waste))
        masks.append(options)
    from functools import lru_cache

    @lru_cache(None)
    def fit(index, available):
        return [(m, c) for m, c in masks[index] if m & available == m]

    def partition(index, remaining, cost, spare, used):
        if not remaining:
            yield (cost, spare), [
                dict(item=k, box=boxes[j])
                for j, m in enumerate(used)
                for i, k in enumerate(items)
                if m >> i & 1
            ]
            return
        if index == len(boxes):
            return
        for mask, waste in fit(index, remaining):
            fee = cost + (s["boxes"][boxes[index]]["fee"] if mask else 0)
            if fee <= s["budget"]:
                yield from partition(index + 1, remaining ^ mask, fee, spare + waste, used + [mask])

    yield from partition(0, (1 << len(items)) - 1, 0, 0, [])


def releases(s):
    parts = s["components"]

    def step(w, remaining, peak, cost, path):
        if not remaining:
            if w > len(s["waves"]):
                yield (peak, cost), path
            return
        if w > len(s["waves"]):
            return
        ready = sorted(
            k for k in remaining if w in parts[k]["allowed"] and not set(parts[k]["after"]) & remaining
        )
        must = {k for k in remaining if max(parts[k]["allowed"]) <= w}
        for n in range(max(1, len(must)), len(ready) + 1):
            for group in combinations(ready, n):
                if not must.issubset(group) or any(a in group and b in group for a, b in s["replicas"]):
                    continue
                work = sum(parts[k]["cost"] for k in group)
                size = work + max(parts[k]["rollback"] for k in group)
                if size <= s["waves"][w - 1]:
                    yield from step(
                        w + 1,
                        remaining - set(group),
                        max(peak, size),
                        cost + work * w,
                        path + [dict(component=k, wave=w) for k in group],
                    )

    yield from step(1, set(parts), 0, 0, [])


def replenish(s):
    # Index by arrival date. Different prefixes with the same stock have identical future options.
    states = {s["initial"]: (1, (0, 0), 1, [])}
    assert sum(s["fixed"] + s["max_order"] * s["price"][i - 1] for i in s["order_days"]) <= s["budget"]
    for day, demand in enumerate(s["demand"], 1):
        order_day = day - s["lead"]
        after = {}
        choices = range(0, s["max_order"] + 1, s["lot"]) if order_day in s["order_days"] else [0]
        for stock, (count, (cash, inventory), ties, history) in states.items():
            for q in choices:
                level = stock + s["scheduled"].get(str(day), 0) + q - demand
                if not s["reserve"] <= level <= s["capacity"] - demand:
                    continue
                score = (
                    cash + (s["fixed"] + q * s["price"][order_day - 1] if q else 0),
                    inventory + level,
                )
                n, best, k, path = after.get(level, (0, (float("inf"), 0), 0, []))
                if score < best:
                    best, k, path = score, 0, history + [(q, level)]
                after[level] = n + count, best, k + ties * (score == best), path
        states = after
    n, best, k, path = states[s["target"]]
    orders = [q for q, _ in path][s["lead"] :] + [0] * s["lead"]
    return dict(
        score=list(best),
        feasible=n,
        optimal=k,
        plan=[dict(day=d, closing=v, order=orders[d - 1]) for d, (_, v) in enumerate(path, 1)],
    )


def compute(i, s):
    if i == 6:
        return replenish(s)
    histogram = Counter()
    plans = {}
    for metric, plan in [schedules, routes, rosters, packs, releases][i - 1](s):
        histogram[metric] += 1
        plans[metric] = plan
    best = min(histogram)
    return dict(score=list(best), feasible=histogram.total(), optimal=histogram[best], plan=plans[best])


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(ROOT))
    for i in range(1, 7):
        t = ROOT / f"tasks/planning/planning-{i:03}"
        answer = compute(i, json.loads((t / "input/addendum.json").read_text(encoding="utf8")))
        checks = runpy.run_path(str(t / "verify.py"))["follow_up"](answer, t)
        if not all(c["passed"] for c in checks):
            raise ValueError((t.name, answer, checks))
        print(t.name, answer["score"], answer["feasible"], answer["optimal"], flush=True)
