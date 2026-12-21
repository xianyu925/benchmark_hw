"""Manual demo entry: runs the sample query and prints the first page."""
import json
from pathlib import Path

from query import paginate


def main():
    data = Path(__file__).resolve().parent / "data"
    rows = json.loads((data / "rows.json").read_text(encoding="utf-8"))
    request = json.loads((data / "request.json").read_text(encoding="utf-8"))
    result = paginate(rows, request)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
