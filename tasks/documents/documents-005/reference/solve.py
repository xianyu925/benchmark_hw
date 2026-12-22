"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


certs = read("certs.json")
rows = []
for lot, (qty, budget, days, cert) in read("lots.json").items():
    options = []
    invalid = []
    for q in read("quotes.json"):
        if q["lot"] != lot:
            continue
        s = q["vendor"]
        total = q["unit"] * qty + (0 if lot == "B" else q["freight"])
        valid = set(certs["held"][s]) - set(certs["revoked"].get(s, []))
        if cert not in valid or q["days"] > days + 2 * (lot == "C") or total > budget:
            invalid.append(s)
        else:
            options.append((total, q["days"], s))
    cost, _, winner = min(options, default=(0, 0, "NONE"))
    rows.append(dict(lot=lot, winner=winner, total=cost, excluded=invalid))

(root / "awards.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
