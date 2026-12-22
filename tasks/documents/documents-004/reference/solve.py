"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


from datetime import date, timedelta

today = "2026-12-01"
p = read("policy.json")
frozen = {k for k, a, b in p["holds"] if a <= today and (b is None or today < b)}
rows = []
for f in read("archive.json"):
    k = f["project"]
    start = max(f["closed"], p["accepted"].get(k, ""))
    end = date.fromisoformat(start) + timedelta(days=p["periods"][f["type"]])
    action = "HOLD" if k in frozen else "PURGE" if end.isoformat() <= today else "KEEP"
    rows.append(dict(id=f["id"], until=end.isoformat(), action=action))

(root / "disposition.json").write_text(
    json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
