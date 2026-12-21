"""Manual demo entry: reads the sample registry and requirements and prints the result."""
import json
from pathlib import Path

from resolver import resolve


def main():
    data = Path(__file__).resolve().parent / "data"
    registry = json.loads((data / "registry.json").read_text(encoding="utf-8"))
    requirements = json.loads((data / "requirements.json").read_text(encoding="utf-8"))
    result = resolve(registry, requirements)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
