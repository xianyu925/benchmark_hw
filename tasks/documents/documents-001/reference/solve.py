"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


revoked = read("revoked.json")
rows = []
for r in read("requests.json"):
    key = r["request_id"]
    if r["date"] < "2026-11-01":
        limit, evidence = 7, ["V1-1"]
    else:
        void = r["special_permit"] and revoked.get(key, "9999") <= r["date"]
        special = r["special_permit"] and not void
        limit = 5 if special else 3
        evidence = ["N2", "N3" if special else "N1"] + (["R1"] if void else [])
    ok = r["trained"] and r["qualified"] and r["days"] <= limit
    rows.append(dict(request_id=key, decision="approve" if ok else "reject", evidence=evidence))

(root / "decisions.json").write_text(
    json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
