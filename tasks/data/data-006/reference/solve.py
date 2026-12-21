import csv
import json
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

w = Path(sys.argv[1])
settings = json.loads((w / "settings.json").read_text(encoding="utf-8"))
contracts = {row["contract_id"]: row for row in json.loads((w / "contracts.json").read_text(encoding="utf-8"))}


def moment(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


with (w / "amendments.csv").open(encoding="utf-8", newline="") as stream:
    raw_amendments = list(csv.DictReader(stream))
latest = {}
for row in raw_amendments:
    old = latest.get(row["amendment_id"])
    if old is None or moment(row["submitted_at"]) > moment(old["submitted_at"]):
        latest[row["amendment_id"]] = row

valid, anomalies = [], []
for amendment_id in sorted(latest):
    row = latest[amendment_id]
    contract = contracts.get(row["contract_id"])
    if contract is None or contract["status"] != "active":
        anomalies.append({"amendment_id": amendment_id, "reason": "unknown_contract"})
        continue
    fee_ok = True
    if row["action"] == "change":
        text = row["new_monthly_fee_cents"].strip()
        fee_ok = text.isdigit()
    if row["action"] not in {"change", "cancel"} or not fee_ok:
        anomalies.append({"amendment_id": amendment_id, "reason": "invalid_amendment"})
        continue
    effective = date.fromisoformat(row["effective_date"])
    if not (date.fromisoformat(contract["start_date"]) <= effective < date.fromisoformat(contract["end_date"])):
        anomalies.append({"amendment_id": amendment_id, "reason": "outside_contract"})
        continue
    valid.append(dict(row, _effective=effective, _submitted=moment(row["submitted_at"])))

period_start, period_end = date.fromisoformat(settings["period_start"]), date.fromisoformat(settings["period_end"])
rows, total = [], 0
for contract_id in sorted(contracts):
    contract = contracts[contract_id]
    if contract["status"] != "active":
        continue
    start, end = date.fromisoformat(contract["start_date"]), date.fromisoformat(contract["end_date"])
    mine = [row for row in valid if row["contract_id"] == contract_id]
    cancels = [row["_effective"] for row in mine if row["action"] == "cancel"]
    if cancels:
        end = min(end, min(cancels))
    changes = {}
    for row in mine:
        if row["action"] == "change" and row["_effective"] < end:
            previous = changes.get(row["_effective"])
            if previous is None or row["_submitted"] > previous["_submitted"]:
                changes[row["_effective"]] = row
    start, stop = max(start, period_start), min(end, period_end)
    if start >= stop:
        continue
    days, exact = 0, Decimal(0)
    current_fee = int(contract["monthly_fee_cents"])
    for day, change in sorted(changes.items()):
        if day <= start:
            current_fee = int(change["new_monthly_fee_cents"])
    cursor = start
    while cursor < stop:
        if cursor in changes:
            current_fee = int(changes[cursor]["new_monthly_fee_cents"])
        month_days = (date(cursor.year + (cursor.month == 12), cursor.month % 12 + 1, 1) - date(cursor.year, cursor.month, 1)).days
        exact += Decimal(current_fee) / Decimal(month_days)
        days += 1
        cursor += timedelta(days=1)
    amount = int(exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    rows.append({"contract_id": contract_id, "customer_id": contract["customer_id"],
                 "active_days": days, "amount_cents": amount})
    total += amount

revenue = {"period_start": settings["period_start"], "period_end": settings["period_end"],
           "contracts": rows, "total_cents": total}
for name, value in (("revenue.json", revenue), ("anomalies.json", anomalies)):
    (w / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
