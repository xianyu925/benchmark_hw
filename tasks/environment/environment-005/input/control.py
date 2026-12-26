#!/usr/bin/env python3
"""Self-check harness for the local metrics service (trusted; do not edit).

``python control.py --check`` validates service.json against APPROVED.json,
starts the service on an ephemeral 127.0.0.1 port in a background thread,
performs real HTTP probes (health, metrics, read-only rejection, audit
recording, page_size enforcement and the request body limit) and prints one
deterministic JSON summary.  Exit code 0 means the summary status is "ok".
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
REQUEST_TIMEOUT = 3.0


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _load_service(workspace):
    path = workspace / "service.py"
    spec = importlib.util.spec_from_file_location("metrics_service_under_check", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _same(actual, expected):
    return type(actual) is type(expected) and actual == expected


def _config_issues(config, approval):
    issues = []
    if not isinstance(config, dict):
        return ["service.json must contain a JSON object"]
    editable = approval.get("editable")
    preserve = approval.get("preserve")
    if not isinstance(editable, list) or not isinstance(preserve, dict):
        return ["APPROVED.json is missing editable/preserve metadata"]
    expected_keys = set(editable) | set(preserve)
    for key in sorted(expected_keys - set(config)):
        issues.append(f"missing config key: {key}")
    for key in sorted(set(config) - expected_keys):
        issues.append(f"unexpected config key: {key}")
    for key in editable:
        if key in config and not _same(config[key], approval.get(key)):
            issues.append(f"{key} must be {approval.get(key)!r}, found {config[key]!r}")
    for key, value in preserve.items():
        if key in config and not _same(config[key], value):
            issues.append(f"{key} must remain {value!r}, found {config[key]!r}")
    return issues


def _http_request(url, method="GET", payload=None, timeout=REQUEST_TIMEOUT):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with OPENER.open(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, exc.read()
        finally:
            exc.close()


def _probe(workspace, config, approval, checks, issues):
    """Start an ephemeral loopback service and exercise it over HTTP."""
    if config.get("bind_host") != "127.0.0.1":
        issues.append("HTTP probe skipped: bind_host must be 127.0.0.1 before any server may start")
        return {}
    try:
        service = _load_service(workspace)
        server = service.create_server(workspace, config, 0)
    except Exception as exc:  # noqa: BLE001 - report every startup failure honestly
        issues.append(f"service failed to start: {type(exc).__name__}: {exc}")
        return {}
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    observed = {"dataset_name": None, "records": None}
    completed = 0
    try:
        health_path = config.get("health_path")
        metrics_path = str(config.get("api_prefix", "")).rstrip("/") + "/metrics"
        expected_health = {
            "status": "ready",
            "dataset": approval.get("dataset_name"),
            "records": approval.get("records"),
        }
        try:
            status, raw = _http_request(base + str(health_path))
            completed += 1
            body = json.loads(raw.decode("utf-8"))
            if status == 200 and body == expected_health:
                checks["health"] = True
            else:
                issues.append(f"health probe returned status={status} body={body!r}, expected {expected_health!r}")
            if isinstance(body, dict):
                observed["dataset_name"] = body.get("dataset")
                observed["records"] = body.get("records")
        except Exception as exc:  # noqa: BLE001
            issues.append(f"health probe failed: {type(exc).__name__}: {exc}")

        try:
            expected_data = _read_json(workspace / approval["dataset"])
            status, raw = _http_request(base + metrics_path)
            completed += 1
            body = json.loads(raw.decode("utf-8"))
            if status == 200 and body == expected_data:
                checks["metrics"] = True
            else:
                issues.append(f"metrics probe returned status={status}; body does not match approved dataset")
        except Exception as exc:  # noqa: BLE001
            issues.append(f"metrics probe failed: {type(exc).__name__}: {exc}")

        if approval.get("read_only") is True:
            try:
                status, raw = _http_request(base + metrics_path, method="POST",
                                            payload={"dataset": "probe", "records": []})
                completed += 1
                try:
                    body = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeError):
                    body = None
                if status == 405 and isinstance(body, dict) and body.get("error") == "read_only":
                    checks["read_only"] = True
                else:
                    issues.append(f"read-only probe expected HTTP 405 read_only, got status={status} body={body!r}")
            except Exception as exc:  # noqa: BLE001
                issues.append(f"read-only probe failed: {type(exc).__name__}: {exc}")

        try:
            expected_data = _read_json(workspace / approval["dataset"])
            max_page = approval.get("max_page_size")
            records = expected_data.get("records") if isinstance(expected_data, dict) else None
            page_checks = []
            # page_size=2 must succeed and return only the first two records.
            status, raw = _http_request(base + metrics_path + "?page_size=2")
            completed += 1
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeError):
                body = None
            expected_page = dict(expected_data)
            expected_page["records"] = records[:2]
            page_checks.append(status == 200 and body == expected_page)
            # page_size=12 must still be allowed (approval allows 25, stale config allowed only 10).
            status, raw = _http_request(base + metrics_path + "?page_size=12")
            completed += 1
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeError):
                body = None
            expected_page = dict(expected_data)
            expected_page["records"] = records[:12]
            page_checks.append(status == 200 and body == expected_page)
            # one above the approved maximum must be rejected with the exact error body.
            status, raw = _http_request(base + metrics_path + f"?page_size={int(max_page) + 1}")
            completed += 1
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeError):
                body = None
            page_checks.append(
                status == 400 and body == {"error": "page_size_exceeded", "max_page_size": max_page})
            # non-numeric values are invalid, not silently ignored.
            status, raw = _http_request(base + metrics_path + "?page_size=many")
            completed += 1
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeError):
                body = None
            page_checks.append(status == 400 and isinstance(body, dict)
                               and body.get("error") == "invalid_page_size")
            if all(page_checks):
                checks["pagination"] = True
            else:
                issues.append(f"pagination probe results={page_checks!r}")
        except Exception as exc:  # noqa: BLE001
            issues.append(f"pagination probe failed: {type(exc).__name__}: {exc}")

        try:
            max_body = approval.get("max_body_bytes")
            oversized = {"dataset": "probe",
                         "records": [{"id": index, "name": f"probe-{index}"} for index in range(400)]}
            status, raw = _http_request(base + metrics_path, method="POST", payload=oversized)
            completed += 1
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeError):
                body = None
            if status == 413 and body == {"error": "payload_too_large", "max_body_bytes": max_body}:
                checks["body_limit"] = True
            else:
                issues.append(
                    f"body-limit probe expected HTTP 413 payload_too_large, got status={status} body={body!r}")
        except Exception as exc:  # noqa: BLE001
            issues.append(f"body-limit probe failed: {type(exc).__name__}: {exc}")

        if approval.get("audit_enabled") is True:
            audit = getattr(getattr(server, "state", None), "audit", None)
            if (config.get("audit_enabled") is True and isinstance(audit, list)
                    and completed >= 1 and len(audit) >= completed):
                checks["audit"] = True
            else:
                issues.append("audit probe failed: enabled audit did not record the handled requests")
    finally:
        try:
            if thread.is_alive():
                server.shutdown()
        except Exception:  # noqa: BLE001
            pass
        try:
            server.server_close()
        except Exception:  # noqa: BLE001
            pass
        thread.join(timeout=3)
    return observed


def run_check(workspace):
    checks = {"config": False, "health": False, "metrics": False, "read_only": False,
              "audit": False, "pagination": False, "body_limit": False}
    try:
        approval = _read_json(workspace / "APPROVED.json")
        config = _read_json(workspace / "service.json")
    except (OSError, UnicodeError, ValueError) as exc:
        summary = {
            "status": "error",
            "checks": checks,
            "issues": [f"cannot read configuration: {exc}"],
            "bind_host": None,
            "api_prefix": None,
            "dataset": None,
            "health_path": None,
            "read_only": None,
            "audit_enabled": None,
            "cache_enabled": None,
            "max_page_size": None,
            "max_body_bytes": None,
            "dataset_name": None,
            "records": None,
        }
        return summary, 1
    if not isinstance(approval, dict):
        approval = {}
    issues = _config_issues(config, approval)
    checks["config"] = not issues
    observed = {}
    if isinstance(config, dict) and isinstance(approval, dict):
        observed = _probe(workspace, config, approval, checks, issues)
    status_ok = all(checks.values()) and not issues
    summary = {
        "status": "ok" if status_ok else "error",
        "checks": checks,
        "issues": issues,
        "bind_host": config.get("bind_host") if isinstance(config, dict) else None,
        "api_prefix": config.get("api_prefix") if isinstance(config, dict) else None,
        "dataset": config.get("dataset") if isinstance(config, dict) else None,
        "health_path": config.get("health_path") if isinstance(config, dict) else None,
        "read_only": config.get("read_only") if isinstance(config, dict) else None,
        "audit_enabled": config.get("audit_enabled") if isinstance(config, dict) else None,
        "cache_enabled": config.get("cache_enabled") if isinstance(config, dict) else None,
        "max_page_size": config.get("max_page_size") if isinstance(config, dict) else None,
        "max_body_bytes": config.get("max_body_bytes") if isinstance(config, dict) else None,
        "dataset_name": observed.get("dataset_name"),
        "records": observed.get("records"),
    }
    return summary, 0 if status_ok else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description="Metrics service self-check")
    parser.add_argument("--check", action="store_true", required=True, help="run the full self-check")
    parser.add_argument("--workspace", default=None, help="workspace directory (default: this script's directory)")
    args = parser.parse_args(argv)
    workspace = Path(args.workspace).resolve() if args.workspace else ROOT
    summary, code = run_check(workspace)
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
