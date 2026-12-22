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


# Reconcile the follow-up case without changing the original decision.
extra = read("addendum.json")
from datetime import date, timedelta

cases = {q["request_id"]: q for q in read("requests.json")}
for seq, when, key, field, value in sorted(extra["edits"]):
    if when <= extra["cutoff"] and seq not in extra["void"]:
        cases[key][field] = value
review = {}
busy = {}
for key in sorted(cases, key=lambda k: (cases[k]["date"], int(k[1:]))):
    q = cases[key]
    d = q["date"]
    cancelled = revoked.get(key, "9999") <= d and q["special_permit"]
    permit = q["special_permit"] and not cancelled
    limit = 5 if permit else 3
    evidence = ["N2", "N3" if permit else "N1"] + (["R1"] if cancelled else [])
    if d < "2026-11-01":
        limit, evidence = 7, ["V1-1"]
    day = date.fromisoformat(d)
    state, conflict = "RULE", ""
    if q["trained"] and q["qualified"] and q["days"] <= limit:
        if day in busy:
            state, conflict = "BUSY", busy[day]
        else:
            state = "BOOKED"
            for j in range(q["days"]):
                busy[day + timedelta(days=j)] = key
    review[key] = [state, conflict, sorted(evidence)]

(root / "review.json").write_text(
    json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
