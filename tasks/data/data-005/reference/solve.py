import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from pathlib import Path

w = Path(sys.argv[1])
config = json.loads((w / "sensors.json").read_text(encoding="utf-8"))
CENT = Decimal("0.01")


def moment(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timezone")
    return parsed.astimezone(timezone.utc)


def label(value):
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


start, end = moment(config["grid_start"]), moment(config["grid_end"])
step = timedelta(minutes=config["step_minutes"])
slots = []
cursor = start
while cursor < end:
    slots.append(cursor)
    cursor += step
index_of = {value: index for index, value in enumerate(slots)}
sensors = config["sensors"]

with (w / "readings.csv").open(encoding="utf-8", newline="") as stream:
    raw = list(csv.DictReader(stream))
latest = {}
for row in raw:
    old = latest.get(row["reading_id"])
    if old is None or moment(row["submitted_at"]) > moment(old["submitted_at"]):
        latest[row["reading_id"]] = row

values, anomalies = {}, []
for reading_id in sorted(latest):
    row = latest[reading_id]
    sensor = sensors.get(row["sensor_id"])
    if sensor is None:
        anomalies.append({"reading_id": reading_id, "reason": "unknown_sensor"})
        continue
    try:
        number = Decimal(row["value"])
        if not number.is_finite():
            raise InvalidOperation
    except InvalidOperation:
        anomalies.append({"reading_id": reading_id, "reason": "invalid_value"})
        continue
    unit = row["unit"]
    if unit not in {"C", "F", "K"}:
        anomalies.append({"reading_id": reading_id, "reason": "invalid_unit"})
        continue
    try:
        when = moment(row["observed_at"])
    except ValueError:
        anomalies.append({"reading_id": reading_id, "reason": "outside_grid"})
        continue
    if when not in index_of:
        anomalies.append({"reading_id": reading_id, "reason": "outside_grid"})
        continue
    if unit == "F":
        number = (number - Decimal(32)) * Decimal(5) / Decimal(9)
    elif unit == "K":
        number = number - Decimal("273.15")
    if not (Decimal(sensor["low"]) <= number <= Decimal(sensor["high"])):
        anomalies.append({"reading_id": reading_id, "reason": "out_of_range"})
        continue
    values.setdefault(row["sensor_id"], {}).setdefault(index_of[when], []).append(number)

series = []
for sensor_id in sorted(sensors):
    observed = {}
    for index, items in values.get(sensor_id, {}).items():
        observed[index] = (sum(items, Decimal(0)) / Decimal(len(items))).quantize(CENT, rounding=ROUND_HALF_UP)
    for index, when in enumerate(slots):
        if index in observed:
            value, status = format(observed[index], ".2f"), "observed"
        else:
            left = max((i for i in observed if i < index), default=None)
            right = min((i for i in observed if i > index), default=None)
            gap = config["max_gap_steps"]
            if left is not None and right is not None and index - left <= gap and right - index <= gap:
                interpolated = observed[left] + (observed[right] - observed[left]) * Decimal(index - left) / Decimal(right - left)
                value = format(interpolated.quantize(CENT, rounding=ROUND_HALF_UP), ".2f")
                status = "interpolated"
            else:
                value, status = None, "missing"
        series.append({"sensor_id": sensor_id, "slot": label(when), "value": value, "status": status})

for name, value in (("series.json", series), ("anomalies.json", anomalies)):
    (w / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
