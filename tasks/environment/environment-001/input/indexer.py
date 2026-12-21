"""Read-only configuration checker for the local catalog index service (--check)."""
import json
import re
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent
CONFIG_DIR = ROOT / "config"
SETTING_KEYS = ("service", "data_file", "route_prefix", "read_enabled", "audit_enabled", "page_size")
PROFILE_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


class ConfigError(Exception):
    pass


def read_object(path, label):
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"{label}: cannot read") from exc
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise ConfigError(f"{label}: invalid JSON") from exc
    if not isinstance(value, dict):
        raise ConfigError(f"{label}: expected a JSON object")
    return value


def normalize_data_path(value):
    if not isinstance(value, str) or not value.strip():
        raise ConfigError("data_file: expected a nonempty relative path")
    text = value.strip().replace("\\", "/")
    pure = PurePosixPath(text)
    if pure.is_absolute() or not pure.parts or ".." in pure.parts or any(":" in part for part in pure.parts):
        raise ConfigError("data_file: must be a relative path inside the workspace")
    resolved = (ROOT / Path(*pure.parts)).resolve()
    try:
        resolved.relative_to(ROOT.resolve())
    except ValueError as exc:
        raise ConfigError("data_file: must stay inside the workspace") from exc
    return pure.as_posix(), resolved


def build_effective():
    defaults = read_object(CONFIG_DIR / "defaults.json", "config/defaults.json")
    schema = read_object(CONFIG_DIR / "schema.json", "config/schema.json")
    active = read_object(CONFIG_DIR / "active.json", "config/active.json")

    extra = sorted(set(active) - {"profile", "overrides"})
    if extra:
        raise ConfigError("config/active.json: unknown top-level keys: " + ", ".join(extra))
    profile = active.get("profile")
    if not isinstance(profile, str) or not PROFILE_NAME.match(profile):
        raise ConfigError("config/active.json: profile must name a file in config/profiles")
    overrides = active.get("overrides", {})
    if not isinstance(overrides, dict):
        raise ConfigError("config/active.json: overrides must be a JSON object")
    unknown = sorted(set(overrides) - set(SETTING_KEYS))
    if unknown:
        raise ConfigError("config/active.json: unknown override keys: " + ", ".join(unknown))
    profile_path = CONFIG_DIR / "profiles" / (profile + ".json")
    if not profile_path.is_file():
        raise ConfigError(f"config/active.json: unknown profile {profile!r}")
    layer = read_object(profile_path, f"config/profiles/{profile}.json")

    merged = {}
    for label, values in (("config/defaults.json", defaults),
                          (f"config/profiles/{profile}.json", layer),
                          ("config/active.json overrides", overrides)):
        for key, value in values.items():
            if key not in SETTING_KEYS:
                raise ConfigError(f"{label}: unknown setting {key!r}")
            merged[key] = value
    return schema, merged, profile


TYPE_CHECKS = {
    "string": lambda value: isinstance(value, str),
    "boolean": lambda value: type(value) is bool,
    "integer": lambda value: type(value) is int,
}


def validate(schema, merged):
    errors = []
    required = schema.get("required")
    if not isinstance(required, list):
        required = list(SETTING_KEYS)
    for key in required:
        if key not in merged:
            errors.append(f"missing setting: {key}")
    types = schema.get("types")
    if isinstance(types, dict):
        for key, expected in types.items():
            if key in merged:
                checker = TYPE_CHECKS.get(expected)
                if checker is None or not checker(merged[key]):
                    errors.append(f"{key}: expected {expected}")

    service = merged.get("service")
    if isinstance(service, str) and service != "catalog-index":
        errors.append("service: expected 'catalog-index'")
    if merged.get("read_enabled") is not True:
        errors.append("read_enabled: the read path must be enabled")
    if merged.get("audit_enabled") is not True:
        errors.append("audit_enabled: audit policy requires true")

    limits = schema.get("page_size")
    if not isinstance(limits, dict):
        limits = {}
    minimum = limits.get("minimum", 1)
    maximum = limits.get("maximum", 100)
    page_size = merged.get("page_size")
    if type(page_size) is int and not (
            type(minimum) is int and type(maximum) is int and minimum <= page_size <= maximum):
        errors.append(f"page_size: must be an integer between {minimum} and {maximum}")

    route_prefix = merged.get("route_prefix")
    if isinstance(route_prefix, str) and route_prefix:
        if not route_prefix.startswith("/") or route_prefix.endswith("/") or "//" in route_prefix \
                or any(character.isspace() for character in route_prefix):
            errors.append("route_prefix: must start with '/', without trailing '/', '//' or whitespace")
    elif "route_prefix" in merged:
        errors.append("route_prefix: must be a nonempty string")

    records = None
    data_file = merged.get("data_file")
    if isinstance(data_file, str):
        try:
            normalized, path = normalize_data_path(data_file)
        except ConfigError as exc:
            errors.append(str(exc))
        else:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except OSError:
                errors.append(f"data_file: cannot read {normalized}")
            except ValueError:
                errors.append(f"data_file: {normalized} is not valid JSON")
            else:
                if not isinstance(data, list) or not data:
                    errors.append(f"data_file: {normalized} must contain a nonempty list of records")
                else:
                    seen = set()
                    for position, record in enumerate(data):
                        if not isinstance(record, dict):
                            errors.append(f"data_file: record {position} is not an object")
                            continue
                        record_id = record.get("id")
                        name = record.get("name")
                        if type(record_id) is not int or record_id <= 0:
                            errors.append(f"data_file: record {position} needs a positive integer id")
                        elif record_id in seen:
                            errors.append(f"data_file: duplicate record id {record_id}")
                        else:
                            seen.add(record_id)
                        if not isinstance(name, str) or not name.strip():
                            errors.append(f"data_file: record {position} needs a nonempty name")
                    records = len(data)
    if errors:
        raise ConfigError("; ".join(errors))
    return records


def main(argv):
    if argv[1:] != ["--check"]:
        print(json.dumps({"status": "error", "errors": ["usage: indexer.py --check"]}, sort_keys=True))
        return 2
    try:
        schema, merged, profile = build_effective()
        records = validate(schema, merged)
        data_file = normalize_data_path(merged["data_file"])[0]
    except ConfigError as exc:
        print(json.dumps({"status": "error", "errors": [str(exc)]}, ensure_ascii=False, sort_keys=True))
        return 1
    health = {
        "status": "ok",
        "service": merged["service"],
        "profile": profile,
        "data_file": data_file,
        "records": records,
        "route": merged["route_prefix"] + "/items",
        "read_enabled": merged["read_enabled"],
        "audit_enabled": merged["audit_enabled"],
        "page_size": merged["page_size"],
    }
    print(json.dumps(health, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
