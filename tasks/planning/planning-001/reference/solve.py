import json
import sys
from pathlib import Path
rows = [{"task_id": "prep", "start": 0, "room": "R1"}, {"task_id": "assay-b", "start": 0, "room": "R2"},
        {"task_id": "assay-a", "start": 3, "room": "R1"}, {"task_id": "report", "start": 5, "room": "R2"}]
(Path(sys.argv[1]) / "schedule.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
