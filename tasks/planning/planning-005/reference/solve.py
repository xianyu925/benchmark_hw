"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


s = read("spec.json")
from itertools import product

parts = s["components"]
for values in product(*(p["allowed"] for p in parts.values())):
    waves = dict(zip(parts, values))
    if any(waves[a] == waves[b] for a, b in s["replicas"]):
        continue
    if any(waves[d] >= waves[k] for k, p in parts.items() for d in p["after"]):
        continue
    for w, limit in enumerate(s["waves"], 1):
        batch = [p for k, p in parts.items() if waves[k] == w]
        if not batch or sum(p["cost"] for p in batch) + max(p["rollback"] for p in batch) > limit:
            break
    else:
        rows = [dict(component=k, wave=v) for k, v in waves.items()]
        break
else:
    raise ValueError("No deployment")

(root / "rollout.json").write_text(
    json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
