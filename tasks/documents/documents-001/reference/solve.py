import json
import sys
from pathlib import Path
w = Path(sys.argv[1])
rows = []
for r in json.loads((w / "requests.json").read_text(encoding="utf-8")):
    limit = 5 if r["special_permit"] else 3
    valid = r["trained"] and r["qualified"] and r["days"] <= limit
    evidence = ["N2"] if not r["trained"] or not r["qualified"] else ["N3" if r["special_permit"] else "N1", "N2"]
    rows.append({"request_id": r["request_id"], "decision": "approve" if valid else "reject", "evidence": evidence})
(w / "decisions.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
