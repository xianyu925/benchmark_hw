import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

w = Path(sys.argv[1])
config = json.loads((w / "config.json").read_text(encoding="utf-8"))


def parse_time(value):
    if not isinstance(value, str) or not value:
        raise ValueError("time")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timezone")
    return parsed.astimezone(timezone.utc)


def read(kind, valid, duplicate_reason):
    kept, quarantine = [], []
    seen = set()
    with (w / ("touchpoints.jsonl" if kind == "touch" else "conversions.jsonl")).open(encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
            except ValueError:
                quarantine.append({"source": kind, "line": line_no, "reason": "invalid_json"})
                continue
            try:
                item = valid(raw)
            except (ValueError, TypeError, KeyError):
                quarantine.append({"source": kind, "line": line_no, "reason": "invalid_record"})
                continue
            if item[0] in seen:
                quarantine.append({"source": kind, "line": line_no, "reason": duplicate_reason})
                continue
            seen.add(item[0])
            kept.append(item[1])
    return kept, quarantine


def valid_touch(raw):
    if not isinstance(raw, dict):
        raise ValueError("object")
    for key in ("event_id", "user_id", "channel", "campaign"):
        if not isinstance(raw.get(key), str) or not raw[key]:
            raise ValueError(key)
    if raw.get("kind") not in {"click", "view"}:
        raise ValueError("kind")
    return raw["event_id"], {"event_id": raw["event_id"], "user_id": raw["user_id"], "kind": raw["kind"],
                             "channel": raw["channel"], "campaign": raw["campaign"],
                             "when": parse_time(raw.get("occurred_at"))}


def valid_conversion(raw):
    if not isinstance(raw, dict):
        raise ValueError("object")
    for key in ("conversion_id", "user_id"):
        if not isinstance(raw.get(key), str) or not raw[key]:
            raise ValueError(key)
    revenue = raw.get("revenue_cents")
    if type(revenue) is not int or revenue <= 0:
        raise ValueError("revenue")
    return raw["conversion_id"], {"conversion_id": raw["conversion_id"], "user_id": raw["user_id"],
                                  "revenue_cents": revenue, "when": parse_time(raw.get("occurred_at"))}


touches, quarantine = read("touch", valid_touch, "duplicate_event_id")
conversions, rejected = read("conversion", valid_conversion, "duplicate_conversion_id")
quarantine += rejected
touches.sort(key=lambda row: row["event_id"])
excluded = set(config["excluded_channels"])
windows = {"click": config["click_window_hours"], "view": config["view_window_hours"]}

attributed = []
for conversion in conversions:
    candidates = []
    for touch in touches:
        if touch["user_id"] != conversion["user_id"] or touch["channel"] in excluded:
            continue
        delta = conversion["when"] - touch["when"]
        if timedelta(0) <= delta <= timedelta(hours=windows[touch["kind"]]):
            candidates.append(touch)
    if candidates:
        chosen = max(candidates, key=lambda row: (row["when"], 1 if row["kind"] == "click" else 0))
        row = {"conversion_id": conversion["conversion_id"], "user_id": conversion["user_id"],
               "revenue_cents": conversion["revenue_cents"], "channel": chosen["channel"],
               "campaign": chosen["campaign"], "touch_event_id": chosen["event_id"], "kind": chosen["kind"]}
    else:
        row = {"conversion_id": conversion["conversion_id"], "user_id": conversion["user_id"],
               "revenue_cents": conversion["revenue_cents"], "channel": "organic",
               "campaign": None, "touch_event_id": None, "kind": None}
    attributed.append(row)

attributed.sort(key=lambda row: row["conversion_id"])
quarantine.sort(key=lambda row: (row["source"], row["line"]))
for name, value in (("attributed.json", attributed), ("quarantine.json", quarantine)):
    (w / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
