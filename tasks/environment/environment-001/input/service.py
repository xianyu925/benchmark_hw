import json
from pathlib import Path
root = Path(__file__).resolve().parent
config = json.loads((root / "config.json").read_text(encoding="utf-8"))
if not config["read_enabled"]:
    raise SystemExit("read feature disabled")
data = json.loads((root / config["data_path"]).read_text(encoding="utf-8"))
print(json.dumps({"health": "ok", "item_count": len(data), "route": config["route_prefix"] + "/items"}))
