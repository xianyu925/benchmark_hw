"""Run the local webhook samples shipped with this project."""
import json
import sys
from pathlib import Path

from webhooks import verify


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("sample_webhooks.json")
    samples = json.loads(path.read_text(encoding="utf-8"))
    matched = 0
    for sample in samples:
        nonces = dict(sample["nonces"])
        try:
            actual = verify(sample["headers"], sample["raw_body"].encode("utf-8"),
                            sample["secret"].encode("utf-8"), sample["now"], nonces, sample["tolerance"])
            error = None
        except Exception as exc:
            actual = None
            error = f"{type(exc).__name__}: {exc}"
        ok = actual is sample["expected"] and not error
        matched += ok
        print(f"{sample['name']}: expected={sample['expected']} actual={actual} "
              f"{'OK' if ok else 'MISMATCH'}{'' if error is None else ' (' + error + ')'}")
    print(f"{matched}/{len(samples)} sample cases matched")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
