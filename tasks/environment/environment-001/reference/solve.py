import json
import sys
from pathlib import Path
path = Path(sys.argv[1]) / "config.json"
config = json.loads(path.read_text(encoding="utf-8"))
config.update(data_path="data/catalog.json", route_prefix="/v1", read_enabled=True)
path.write_text(json.dumps(config, indent=2), encoding="utf-8")
