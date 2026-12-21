import json
from datetime import datetime, timezone, timedelta

from bench.checks import check, output_json, inputs_unchanged

ATTRIBUTION_FIELDS = {"conversion_id", "user_id", "revenue_cents", "channel", "campaign", "touch_event_id", "kind"}
QUARANTINE_FIELDS = {"source", "line", "reason"}


def parse_time(value):
    if not isinstance(value, str) or not value:
        raise ValueError("time")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timezone")
    return parsed.astimezone(timezone.utc)


def oracle(task_dir):
    source = task_dir / "input"
    config = json.loads((source / "config.json").read_text(encoding="utf-8"))
    quarantined, touches, conversions = [], [], []

    def scan(kind, seen, duplicate):
        rows = []
        path = source / ("touchpoints.jsonl" if kind == "touch" else "conversions.jsonl")
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
            except ValueError:
                quarantined.append({"source": kind, "line": line_no, "reason": "invalid_json"})
                continue
            try:
                if not isinstance(raw, dict):
                    raise ValueError
                if kind == "touch":
                    if not all(isinstance(raw.get(k), str) and raw[k] for k in ("event_id", "user_id", "channel", "campaign")):
                        raise ValueError
                    if raw.get("kind") not in {"click", "view"}:
                        raise ValueError
                    item = {"event_id": raw["event_id"], "user_id": raw["user_id"], "kind": raw["kind"],
                            "channel": raw["channel"], "campaign": raw["campaign"], "when": parse_time(raw.get("occurred_at"))}
                    identity = item["event_id"]
                else:
                    if not all(isinstance(raw.get(k), str) and raw[k] for k in ("conversion_id", "user_id")):
                        raise ValueError
                    if type(raw.get("revenue_cents")) is not int or raw["revenue_cents"] <= 0:
                        raise ValueError
                    item = {"conversion_id": raw["conversion_id"], "user_id": raw["user_id"],
                            "revenue_cents": raw["revenue_cents"], "when": parse_time(raw.get("occurred_at"))}
                    identity = item["conversion_id"]
            except (ValueError, TypeError, KeyError):
                quarantined.append({"source": kind, "line": line_no, "reason": "invalid_record"})
                continue
            if identity in seen:
                quarantined.append({"source": kind, "line": line_no, "reason": duplicate})
            else:
                seen.add(identity)
                rows.append(item)
        return rows

    touches = scan("touch", set(), "duplicate_event_id")
    conversions = scan("conversion", set(), "duplicate_conversion_id")
    touches.sort(key=lambda row: row["event_id"])
    excluded, result = set(config["excluded_channels"]), []
    limits = {"click": config["click_window_hours"], "view": config["view_window_hours"]}
    for conversion in conversions:
        candidates = []
        for touch in touches:
            if touch["user_id"] != conversion["user_id"] or touch["channel"] in excluded:
                continue
            delta = conversion["when"] - touch["when"]
            if timedelta(0) <= delta <= timedelta(hours=limits[touch["kind"]]):
                candidates.append(touch)
        if candidates:
            best = max(candidates, key=lambda t: (t["when"], 1 if t["kind"] == "click" else 0))
            result.append({"conversion_id": conversion["conversion_id"], "user_id": conversion["user_id"],
                           "revenue_cents": conversion["revenue_cents"], "channel": best["channel"],
                           "campaign": best["campaign"], "touch_event_id": best["event_id"], "kind": best["kind"]})
        else:
            result.append({"conversion_id": conversion["conversion_id"], "user_id": conversion["user_id"],
                           "revenue_cents": conversion["revenue_cents"], "channel": "organic",
                           "campaign": None, "touch_event_id": None, "kind": None})
    return sorted(result, key=lambda r: r["conversion_id"]), sorted(quarantined, key=lambda r: (r["source"], r["line"]))


def evaluate(workspace, task_dir):
    want_attr, want_quarantine = oracle(task_dir)
    attributed = output_json(workspace / "attributed.json")
    quarantine = output_json(workspace / "quarantine.json")
    attr_ok = isinstance(attributed, list)
    if attr_ok:
        for row in attributed:
            if not isinstance(row, dict) or set(row) != ATTRIBUTION_FIELDS:
                attr_ok = False
                break
            if not all(isinstance(row.get(k), str) and row[k] for k in ("conversion_id", "user_id", "channel")):
                attr_ok = False
                break
            if type(row.get("revenue_cents")) is not int or row["revenue_cents"] <= 0:
                attr_ok = False
                break
            for key in ("campaign", "touch_event_id", "kind"):
                if row.get(key) is not None and not isinstance(row[key], str):
                    attr_ok = False
                    break
            if row.get("kind") not in {None, "click", "view"}:
                attr_ok = False
                break
            if not attr_ok:
                break
        if attr_ok:
            attr_ok = sorted(attributed, key=lambda r: r["conversion_id"]) == want_attr
    quarantine_ok = isinstance(quarantine, list)
    if quarantine_ok:
        for row in quarantine:
            if (not isinstance(row, dict) or set(row) != QUARANTINE_FIELDS
                    or row.get("source") not in {"touch", "conversion"} or type(row.get("line")) is not int
                    or row.get("reason") not in {"invalid_json", "invalid_record", "duplicate_event_id", "duplicate_conversion_id"}):
                quarantine_ok = False
                break
        if quarantine_ok:
            got = sorted(quarantine, key=lambda r: (r["source"], r["line"]))
            quarantine_ok = got == want_quarantine
    return [
        check("attributed", attr_ok, "时区、回看窗口、渠道排除与择优规则正确"),
        check("quarantine", quarantine_ok, "损坏行、非法记录与重复 ID 被正确隔离"),
        check("readonly_inputs", inputs_unchanged(workspace, task_dir,
              ["touchpoints.jsonl", "conversions.jsonl", "config.json"]), "事件流与配置保持原样", "constraint"),
    ]
