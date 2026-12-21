import csv
import json

from bench.checks import check, output_json, inputs_unchanged

INVENTORY_FIELDS = {"isbn13", "title", "author", "representative_holding_id", "total_copies", "libraries"}
ANOMALY_FIELDS = {"holding_id", "reason"}


def check13(first12):
    value = sum(int(ch) * (1 if i % 2 == 0 else 3) for i, ch in enumerate(first12))
    return str((10 - value % 10) % 10)


def isbn13(raw):
    value = raw.replace(" ", "").replace("-", "").upper()
    if len(value) == 10 and value[:9].isdigit() and (value[9].isdigit() or value[9] == "X"):
        nums = [int(ch) for ch in value[:9]] + ([10] if value[9] == "X" else [int(value[9])])
        if sum((10 - i) * digit for i, digit in enumerate(nums)) % 11:
            return None
        base = "978" + value[:9]
        return base + check13(base)
    if len(value) == 13 and value.isdigit():
        return value if sum(int(ch) * (1 if i % 2 == 0 else 3) for i, ch in enumerate(value)) % 10 == 0 else None
    return None


def oracle(task_dir):
    with (task_dir / "input" / "catalog.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    groups, anomalies = {}, []
    for row in rows:
        if row["status"] == "withdrawn":
            continue
        isbn = isbn13(row["isbn"])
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
        rep = min(items, key=lambda row: (-int(row["acquired_at"].replace("-", "")), row["holding_id"]))
        libraries = {}
        for row in items:
            libraries[row["library"]] = libraries.get(row["library"], 0) + row["_copies"]
        inventory.append({
            "isbn13": isbn, "title": rep["title"], "author": rep["author"],
            "representative_holding_id": rep["holding_id"],
            "total_copies": sum(row["_copies"] for row in items),
            "libraries": [{"library": name, "copies": libraries[name]} for name in sorted(libraries)],
        })
    return sorted(inventory, key=lambda r: r["isbn13"]), sorted(anomalies, key=lambda r: r["holding_id"])


def evaluate(workspace, task_dir):
    want_inventory, want_anomalies = oracle(task_dir)
    inventory = output_json(workspace / "inventory.json")
    anomalies = output_json(workspace / "anomalies.json")
    inventory_ok = isinstance(inventory, list)
    if inventory_ok:
        for row in inventory:
            if not isinstance(row, dict) or set(row) != INVENTORY_FIELDS:
                inventory_ok = False
                break
            if not all(isinstance(row.get(k), str) and row[k] for k in ("isbn13", "title", "author", "representative_holding_id")):
                inventory_ok = False
                break
            if type(row.get("total_copies")) is not int or row["total_copies"] <= 0:
                inventory_ok = False
                break
            libs = row.get("libraries")
            if not isinstance(libs, list) or not libs:
                inventory_ok = False
                break
            for lib in libs:
                if (not isinstance(lib, dict) or set(lib) != {"library", "copies"}
                        or not isinstance(lib.get("library"), str) or type(lib.get("copies")) is not int or lib["copies"] <= 0):
                    inventory_ok = False
                    break
            if not inventory_ok or [lib["library"] for lib in libs] != sorted(lib["library"] for lib in libs):
                inventory_ok = False
                break
        if inventory_ok:
            inventory_ok = sorted(inventory, key=lambda r: r["isbn13"]) == want_inventory
    anomaly_ok = isinstance(anomalies, list)
    if anomaly_ok:
        for row in anomalies:
            if (not isinstance(row, dict) or set(row) != ANOMALY_FIELDS
                    or not all(isinstance(row.get(k), str) for k in ANOMALY_FIELDS)
                    or row.get("reason") not in {"invalid_isbn", "invalid_copies"}):
                anomaly_ok = False
                break
        if anomaly_ok:
            anomaly_ok = sorted(anomalies, key=lambda r: r["holding_id"]) == want_anomalies
    return [
        check("inventory", inventory_ok, "ISBN 校验与转换、代表馆藏和跨馆聚合正确"),
        check("anomalies", anomaly_ok, "active 馆藏异常被按优先级隔离"),
        check("readonly_inputs", inputs_unchanged(workspace, task_dir, ["catalog.csv"]),
              "图书馆藏原始 CSV 保持原样", "constraint"),
    ]
