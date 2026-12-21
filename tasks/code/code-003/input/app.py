"""Print decisions for the sample requests shipped with this project."""
import json
import sys
from pathlib import Path

from evaluator import decide


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("public_cases.json")
    cases = json.loads(path.read_text(encoding="utf-8"))
    matched = 0
    for case in cases:
        actual = decide(case["policy"], case["request"])
        ok = actual == case["expected"]
        matched += ok
        print(f"{case['name']}: expected={case['expected']} actual={actual} {'OK' if ok else 'MISMATCH'}")
    print(f"{matched}/{len(cases)} sample cases matched")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
