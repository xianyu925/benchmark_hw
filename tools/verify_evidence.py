"""Check archive bytes against the stored manifest; does not certify scientific validity."""
import argparse
import hashlib
import json
from pathlib import Path


def verify(path):
    root = Path(path).resolve()
    manifest_path = root / "archive_sha256.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    if not isinstance(manifest, dict) or not manifest:
        raise ValueError("Manifest must be a nonempty object")
    files = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p != manifest_path}
    if files != set(manifest):
        raise ValueError("Archive has missing or extra files")
    for name, expected in manifest.items():
        target = (root / name).resolve()
        if not target.is_relative_to(root) or not isinstance(expected, str):
            raise ValueError("Manifest contains an invalid path or hash")
        if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Hash mismatch: {name}")
    return len(files)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", nargs="?", help="Archive directory; omit to verify all evidence archives")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    paths = [Path(args.archive)] if args.archive else sorted(p.parent for p in (root / "evidence").glob("*/archive_sha256.json"))
    if not paths:
        parser.error("No evidence archives found")
    failed = False
    for path in paths:
        try:
            print(f"OK {path.name}: {verify(path)} files")
        except (OSError, ValueError) as exc:
            print(f"ERROR {path.name}: {exc}")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
