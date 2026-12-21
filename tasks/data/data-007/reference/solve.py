import csv
import json
import sys
from pathlib import Path

w = Path(sys.argv[1])


def isbn13_check(first12):
    total = sum(int(digit) * (1 if index % 2 == 0 else 3) for index, digit in enumerate(first12))
    return str((10 - total % 10) % 10)


def normalize_isbn(raw):
    value = raw.replace(" ", "").replace("-", "").upper()
    if len(value) == 10 and value[:9].isdigit() and (value[9].isdigit() or value[9] == "X"):
        digits = [int(ch) for ch in value[:9]] + [10 if value[9] == "X" else int(value[9])]
        if sum((10 - index) * digit for index, digit in enumerate(digits)) % 11:
            return None
        first12 = "978" + value[:9]
        return first12 + isbn13_check(first12)
    if len(value) == 13 and value.isdigit():
        if sum(int(ch) * (1 if index % 2 == 0 else 3) for index, ch in enumerate(value)) % 10:
            return None
        return value
    return None


with (w / "catalog.csv").open(encoding="utf-8", newline="") as stream:
    rows = list(csv.DictReader(stream))

groups, anomalies = {}, []
for row in rows:
    if row["status"] == "withdrawn":
        continue
    isbn = normalize_isbn(row["isbn"])
    if isbn is None:
        anomalies.append({"holding_id": row["holding_id"], "reason": "invalid_isbn"})
        continue
    copies = row["copies"].strip()
    if not copies.isdigit() or int(copies) <= 0:
        anomalies.append({"holding_id": row["holding_id"], "reason": "invalid_copies"})
        continue
    groups.setdefault(isbn, []).append(dict(row, _isbn=isbn, _copies=int(copies)))

inventory = []
for isbn, items in groups.items():
    representative = min(items, key=lambda row: (-int(row["acquired_at"].replace("-", "")), row["holding_id"]))
    libraries = {}
    for row in items:
        libraries[row["library"]] = libraries.get(row["library"], 0) + row["_copies"]
    inventory.append({
        "isbn13": isbn,
        "title": representative["title"],
        "author": representative["author"],
        "representative_holding_id": representative["holding_id"],
        "total_copies": sum(row["_copies"] for row in items),
        "libraries": [{"library": name, "copies": libraries[name]} for name in sorted(libraries)],
    })
inventory.sort(key=lambda row: row["isbn13"])
for name, value in (("inventory.json", inventory), ("anomalies.json", anomalies)):
    (w / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
