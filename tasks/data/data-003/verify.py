import json
import re
import unicodedata
from datetime import datetime

from bench.checks import check, output_json, inputs_unchanged

CLUSTER_FIELDS = {"cluster_id", "primary_record_id", "name", "email", "phone", "member_ids", "all_emails", "all_phones"}
REJECT_FIELDS = {"record_id", "reason"}


def norm_email(value):
    email = unicodedata.normalize("NFKC", value or "").strip().lower()
    return email if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) else None


def norm_phone(value, country, dialing):
    phone = re.sub(r"[\s\-().]+", "", unicodedata.normalize("NFKC", value or "").strip())
    if phone.startswith("00"):
        phone = "+" + phone[2:]
    if not phone.startswith("+"):
        if country not in dialing:
            return None
        phone = dialing[country] + phone
    return phone if re.fullmatch(r"\+[0-9]{8,15}", phone) else None


def oracle(task_dir):
    source = task_dir / "input"
    records = json.loads((source / "records.json").read_text(encoding="utf-8"))
    config = json.loads((source / "config.json").read_text(encoding="utf-8"))
    priority, dialing = config["source_priority"], config["dialing_codes"]
    rows = []
    for record in records:
        if record["status"] == "deleted":
            continue
        when = datetime.fromisoformat(record["updated_at"].replace("Z", "+00:00"))
        rows.append(dict(record, _e=norm_email(record["email"]), _p=norm_phone(record["phone"], record["country"], dialing),
                         _when=when, _key=(-when.timestamp(), -priority[record["source"]], record["record_id"])))
    rows.sort(key=lambda r: r["_key"])
    parent = {row["record_id"]: row["record_id"] for row in rows}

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
    for row in rows:
        for prefix, value in (("e:", row["_e"]), ("p:", row["_p"])):
            if value is None:
                continue
            key = prefix + value
            if key in owners:
                union(row["record_id"], owners[key])
            else:
                owners[key] = row["record_id"]
    groups, rejected = {}, []
    for row in rows:
        if row["_e"] is None and row["_p"] is None:
            rejected.append({"record_id": row["record_id"], "reason": "missing_valid_identifier"})
        else:
            groups.setdefault(find(row["record_id"]), []).append(row)
    clusters = []
    for members in groups.values():
        members.sort(key=lambda r: r["_key"])
        primary = members[0]
        clusters.append({
            "cluster_id": primary["record_id"], "primary_record_id": primary["record_id"],
            "name": " ".join(primary["name"].split()),
            "email": next((r["_e"] for r in members if r["_e"] is not None), None),
            "phone": next((r["_p"] for r in members if r["_p"] is not None), None),
            "member_ids": sorted(r["record_id"] for r in members),
            "all_emails": sorted({r["_e"] for r in members if r["_e"] is not None}),
            "all_phones": sorted({r["_p"] for r in members if r["_p"] is not None}),
        })
    return sorted(clusters, key=lambda r: r["cluster_id"]), sorted(rejected, key=lambda r: r["record_id"])


def evaluate(workspace, task_dir):
    want_clusters, want_rejected = oracle(task_dir)
    clusters = output_json(workspace / "clusters.json")
    rejected = output_json(workspace / "rejected.json")
    cluster_ok = isinstance(clusters, list)
    if cluster_ok:
        for row in clusters:
            if not isinstance(row, dict) or set(row) != CLUSTER_FIELDS:
                cluster_ok = False
                break
            if not all(isinstance(row.get(k), str) and row[k] for k in ("cluster_id", "primary_record_id")):
                cluster_ok = False
                break
            if not isinstance(row.get("name"), str):
                cluster_ok = False
                break
            if row.get("email") is not None and not isinstance(row["email"], str):
                cluster_ok = False
                break
            if row.get("phone") is not None and not isinstance(row["phone"], str):
                cluster_ok = False
                break
            for key in ("member_ids", "all_emails", "all_phones"):
                value = row.get(key)
                if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                    cluster_ok = False
                    break
                if value != sorted(value):
                    cluster_ok = False
                    break
            if not cluster_ok:
                break
        if cluster_ok:
            cluster_ok = sorted(clusters, key=lambda r: r["cluster_id"]) == want_clusters
    reject_ok = isinstance(rejected, list)
    if reject_ok:
        for row in rejected:
            if (not isinstance(row, dict) or set(row) != REJECT_FIELDS
                    or row.get("reason") != "missing_valid_identifier" or not isinstance(row.get("record_id"), str)):
                reject_ok = False
                break
        if reject_ok:
            reject_ok = sorted(rejected, key=lambda r: r["record_id"]) == want_rejected
    return [
        check("clusters", cluster_ok, "传递身份归并、主记录选择与规范化字段正确"),
        check("rejected", reject_ok, "无有效联系方式的 active 记录被正确拒绝"),
        check("readonly_inputs", inputs_unchanged(workspace, task_dir, ["records.json", "config.json"]),
              "客户原始记录与配置保持原样", "constraint"),
    ]
