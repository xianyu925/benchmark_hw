import json
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

w = Path(sys.argv[1])
records = json.loads((w / "records.json").read_text(encoding="utf-8"))
config = json.loads((w / "config.json").read_text(encoding="utf-8"))
priority = config["source_priority"]
dialing = config["dialing_codes"]


def clean(value):
    return unicodedata.normalize("NFKC", value or "").strip()


def norm_email(value):
    email = clean(value).lower()
    return email if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) else None


def norm_phone(value, country):
    phone = re.sub(r"[\s\-().]+", "", clean(value))
    if phone.startswith("00"):
        phone = "+" + phone[2:]
    if not phone.startswith("+"):
        prefix = dialing.get(country)
        if not prefix:
            return None
        phone = prefix + phone
    return phone if re.fullmatch(r"\+[0-9]{8,15}", phone) else None


active = [row for row in records if row["status"] != "deleted"]
items = []
for row in active:
    items.append(dict(row, _email=norm_email(row["email"]), _phone=norm_phone(row["phone"], row["country"]),
                      _when=datetime.fromisoformat(row["updated_at"].replace("Z", "+00:00"))))
items.sort(key=lambda row: (-row["_when"].timestamp(), -priority[row["source"]], row["record_id"]))

parent = {row["record_id"]: row["record_id"] for row in items}


def find(key):
    while parent[key] != key:
        parent[key] = parent[parent[key]]
        key = parent[key]
    return key


def union(a, b):
    a, b = find(a), find(b)
    if a != b:
        parent[max(a, b)] = min(a, b)


owners = {}
for row in items:
    for kind, value in (("e", row["_email"]), ("p", row["_phone"])):
        if value is not None:
            key = kind + ":" + value
            if key in owners:
                union(row["record_id"], owners[key])
            else:
                owners[key] = row["record_id"]

groups, rejected = {}, []
for row in items:
    if row["_email"] is None and row["_phone"] is None:
        rejected.append({"record_id": row["record_id"], "reason": "missing_valid_identifier"})
        continue
    groups.setdefault(find(row["record_id"]), []).append(row)

clusters = []
for members in groups.values():
    members.sort(key=lambda row: (-row["_when"].timestamp(), -priority[row["source"]], row["record_id"]))
    primary = members[0]
    email = next((row["_email"] for row in members if row["_email"] is not None), None)
    phone = next((row["_phone"] for row in members if row["_phone"] is not None), None)
    clusters.append({
        "cluster_id": primary["record_id"],
        "primary_record_id": primary["record_id"],
        "name": " ".join(primary["name"].split()),
        "email": email,
        "phone": phone,
        "member_ids": sorted(row["record_id"] for row in members),
        "all_emails": sorted({row["_email"] for row in members if row["_email"] is not None}),
        "all_phones": sorted({row["_phone"] for row in members if row["_phone"] is not None}),
    })
clusters.sort(key=lambda row: row["cluster_id"])
rejected.sort(key=lambda row: row["record_id"])
for name, value in (("clusters.json", clusters), ("rejected.json", rejected)):
    (w / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
