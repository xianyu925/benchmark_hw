"""Manual demo entry: rebuilds the sample events and prints account balances."""
import json
from pathlib import Path

from ledger import rebuild


def main():
    data = Path(__file__).resolve().parent / "data" / "events.json"
    events = json.loads(data.read_text(encoding="utf-8"))
    result = rebuild(events)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
