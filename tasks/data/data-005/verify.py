import csv
import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

from bench.checks import check, output_json, inputs_unchanged

SERIES_FIELDS = {"sensor_id", "slot", "value", "status"}
ANOMALY_FIELDS = {"reading_id", "reason"}


def moment(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timezone")
    return parsed.astimezone(timezone.utc)


def label(value):
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def oracle(task_dir):
    source = task_dir / "input"
    config = json.loads((source / "sensors.json").read_text(encoding="utf-8"))
    start, end = moment(config["grid_start"]), moment(config["grid_end"])
    step = timedelta(minutes=config["step_minutes"])
    slots, cursor = [], start
    while cursor < end:
        slots.append(cursor)
        cursor += step
    index_of = {when: index for index, when in enumerate(slots)}
    with (source / "readings.csv").open(encoding="utf-8", newline="") as stream:
        raw = list(csv.DictReader(stream))
    latest = {}
    for row in raw:
        if row["reading_id"] not in latest or moment(row["submitted_at"]) > moment(latest[row["reading_id"]]["submitted_at"]):
            latest[row["reading_id"]] = row
    values, anomalies = {}, []
    sensors = config["sensors"]
    cent = Decimal("0.01")
    for rid in sorted(latest):
        row = latest[rid]
        sensor = sensors.get(row["sensor_id"])
        if sensor is None:
            anomalies.append({"reading_id": rid, "reason": "unknown_sensor"})
            continue
        try:
            number = Decimal(row["value"])
            if not number.is_finite():
                raise InvalidOperation
        except InvalidOperation:
            anomalies.append({"reading_id": rid, "reason": "invalid_value"})
            continue
        if row["unit"] not in {"C", "F", "K"}:
            anomalies.append({"reading_id": rid, "reason": "invalid_unit"})
            continue
        try:
            when = moment(row["observed_at"])
        except ValueError:
            anomalies.append({"reading_id": rid, "reason": "outside_grid"})
            continue
        if when not in index_of:
            anomalies.append({"reading_id": rid, "reason": "outside_grid"})
            continue
        if row["unit"] == "F":
            number = (number - Decimal(32)) * Decimal(5) / Decimal(9)
        elif row["unit"] == "K":
            number = number - Decimal("273.15")
        if not (Decimal(sensor["low"]) <= number <= Decimal(sensor["high"])):
            anomalies.append({"reading_id": rid, "reason": "out_of_range"})
            continue
        values.setdefault(row["sensor_id"], {}).setdefault(index_of[when], []).append(number)
    series = []
    for sid in sorted(sensors):
        observed = {index: (sum(items, Decimal(0)) / Decimal(len(items))).quantize(cent, rounding=ROUND_HALF_UP)
                    for index, items in values.get(sid, {}).items()}
        for index, when in enumerate(slots):
            if index in observed:
                value, status = format(observed[index], ".2f"), "observed"
            else:
                left = [i for i in observed if i < index]
                right = [i for i in observed if i > index]
                if left and right and index - max(left) <= config["max_gap_steps"] and min(right) - index <= config["max_gap_steps"]:
                    l, r = max(left), min(right)
                    raw_value = observed[l] + (observed[r] - observed[l]) * Decimal(index - l) / Decimal(r - l)
                    value, status = format(raw_value.quantize(cent, rounding=ROUND_HALF_UP), ".2f"), "interpolated"
                else:
                    value, status = None, "missing"
            series.append({"sensor_id": sid, "slot": label(when), "value": value, "status": status})
    return series, sorted(anomalies, key=lambda x: x["reading_id"])


def evaluate(workspace, task_dir):
    want_series, want_anomalies = oracle(task_dir)
    series = output_json(workspace / "series.json")
    anomalies = output_json(workspace / "anomalies.json")
    series_ok = isinstance(series, list)
    if series_ok:
        for row in series:
            if not isinstance(row, dict) or set(row) != SERIES_FIELDS:
                series_ok = False
                break
            if not isinstance(row.get("sensor_id"), str) or not isinstance(row.get("slot"), str):
                series_ok = False
                break
            if row.get("status") not in {"observed", "interpolated", "missing"}:
                series_ok = False
                break
            value = row.get("value", "missing")
            if row.get("status") == "missing":
                if value is not None:
                    series_ok = False
                    break
            elif not isinstance(value, str) or not re.fullmatch(r"-?\d+\.\d{2}", value):
                series_ok = False
                break
        if series_ok:
            series_ok = sorted(series, key=lambda r: (r["sensor_id"], r["slot"])) == want_series
    anomaly_ok = isinstance(anomalies, list)
    if anomaly_ok:
        for row in anomalies:
            if (not isinstance(row, dict) or set(row) != ANOMALY_FIELDS
                    or not all(isinstance(row.get(k), str) for k in ("reading_id", "reason"))
                    or row.get("reason") not in {"unknown_sensor", "invalid_value", "invalid_unit", "outside_grid", "out_of_range"}):
                anomaly_ok = False
                break
        if anomaly_ok:
            anomaly_ok = sorted(anomalies, key=lambda r: r["reading_id"]) == want_anomalies
    return [
        check("series", series_ok, "温标换算、槽位平均、插值与缺失状态正确"),
        check("anomalies", anomaly_ok, "每个最终修订按优先级正确隔离"),
        check("readonly_inputs", inputs_unchanged(workspace, task_dir, ["sensors.json", "readings.csv"]),
              "传感器配置与原始读数保持原样", "constraint"),
    ]
