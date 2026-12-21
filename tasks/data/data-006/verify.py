import csv
import json
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

from bench.checks import check, output_json, inputs_unchanged

CONTRACT_FIELDS = {"contract_id", "customer_id", "active_days", "amount_cents"}
ANOMALY_FIELDS = {"amendment_id", "reason"}


def instant(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def oracle(task_dir):
    source = task_dir / "input"
    settings = json.loads((source / "settings.json").read_text(encoding="utf-8"))
    contracts = {row["contract_id"]: row for row in json.loads((source / "contracts.json").read_text(encoding="utf-8"))}
    with (source / "amendments.csv").open(encoding="utf-8", newline="") as stream:
        raw = list(csv.DictReader(stream))
    latest = {}
    for row in raw:
        old = latest.get(row["amendment_id"])
        if old is None or instant(row["submitted_at"]) > instant(old["submitted_at"]):
            latest[row["amendment_id"]] = row
    valid, anomalies = [], []
    for amendment_id in sorted(latest):
        row = latest[amendment_id]
        contract = contracts.get(row["contract_id"])
        if contract is None or contract["status"] != "active":
            anomalies.append({"amendment_id": amendment_id, "reason": "unknown_contract"})
            continue
        fee_text = row["new_monthly_fee_cents"].strip()
        if row["action"] not in {"change", "cancel"} or (row["action"] == "change" and not fee_text.isdigit()):
            anomalies.append({"amendment_id": amendment_id, "reason": "invalid_amendment"})
            continue
        effective = date.fromisoformat(row["effective_date"])
        if not (date.fromisoformat(contract["start_date"]) <= effective < date.fromisoformat(contract["end_date"])):
            anomalies.append({"amendment_id": amendment_id, "reason": "outside_contract"})
            continue
        valid.append(dict(row, _date=effective, _submitted=instant(row["submitted_at"])))
    p_start, p_end = date.fromisoformat(settings["period_start"]), date.fromisoformat(settings["period_end"])
    rows = []
    for contract_id in sorted(contracts):
        contract = contracts[contract_id]
        if contract["status"] != "active":
            continue
        start, end = date.fromisoformat(contract["start_date"]), date.fromisoformat(contract["end_date"])
        mine = [row for row in valid if row["contract_id"] == contract_id]
        cancels = [row["_date"] for row in mine if row["action"] == "cancel"]
        if cancels:
            end = min(end, min(cancels))
        changes = {}
        for row in mine:
            if row["action"] == "change" and row["_date"] < end:
                old = changes.get(row["_date"])
                if old is None or row["_submitted"] > old["_submitted"]:
                    changes[row["_date"]] = row
        first, last = max(start, p_start), min(end, p_end)
        if first >= last:
            continue
        fee = int(contract["monthly_fee_cents"])
        for day in sorted(changes):
            if day <= first:
                fee = int(changes[day]["new_monthly_fee_cents"])
        exact, count, cursor = Decimal(0), 0, first
        while cursor < last:
            if cursor in changes:
                fee = int(changes[cursor]["new_monthly_fee_cents"])
            next_month = date(cursor.year + (cursor.month == 12), cursor.month % 12 + 1, 1)
            month_days = (next_month - date(cursor.year, cursor.month, 1)).days
            exact += Decimal(fee) / Decimal(month_days)
            count += 1
            cursor += timedelta(days=1)
        rows.append({"contract_id": contract_id, "customer_id": contract["customer_id"],
                     "active_days": count, "amount_cents": int(exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP))})
    return {"period_start": settings["period_start"], "period_end": settings["period_end"],
            "contracts": rows, "total_cents": sum(r["amount_cents"] for r in rows)}, anomalies


def evaluate(workspace, task_dir):
    want_revenue, want_anomalies = oracle(task_dir)
    revenue = output_json(workspace / "revenue.json")
    anomalies = output_json(workspace / "anomalies.json")
    row_fields = {"period_start", "period_end", "contracts", "total_cents"}
    revenue_ok = isinstance(revenue, dict) and set(revenue) == row_fields
    if revenue_ok:
        revenue_ok = (revenue.get("period_start") == want_revenue["period_start"]
                      and revenue.get("period_end") == want_revenue["period_end"]
                      and isinstance(revenue.get("contracts"), list)
                      and type(revenue.get("total_cents")) is int)
    if revenue_ok:
        for row in revenue["contracts"]:
            if (not isinstance(row, dict) or set(row) != CONTRACT_FIELDS
                    or not all(isinstance(row.get(k), str) for k in ("contract_id", "customer_id"))
                    or type(row.get("active_days")) is not int or row["active_days"] <= 0
                    or type(row.get("amount_cents")) is not int or row["amount_cents"] < 0):
                revenue_ok = False
                break
        if revenue_ok:
            got = sorted(revenue["contracts"], key=lambda r: r["contract_id"])
            revenue_ok = got == want_revenue["contracts"] and revenue["total_cents"] == want_revenue["total_cents"]
    anomaly_ok = isinstance(anomalies, list)
    if anomaly_ok:
        for row in anomalies:
            if (not isinstance(row, dict) or set(row) != ANOMALY_FIELDS
                    or not all(isinstance(row.get(k), str) for k in ANOMALY_FIELDS)
                    or row["reason"] not in {"unknown_contract", "invalid_amendment", "outside_contract"}):
                anomaly_ok = False
                break
        if anomaly_ok:
            anomaly_ok = sorted(anomalies, key=lambda r: r["amendment_id"]) == want_anomalies
    return [
        check("revenue", revenue_ok, "合同生效区间、变更优先级、取消与按日金额正确"),
        check("anomalies", anomaly_ok, "最终修订按优先级归类正确"),
        check("readonly_inputs", inputs_unchanged(workspace, task_dir, ["contracts.json", "amendments.csv", "settings.json"]),
              "合同、修订与报告期设置保持原样", "constraint"),
    ]
