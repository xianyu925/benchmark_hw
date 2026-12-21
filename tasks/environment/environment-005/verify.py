"""Trusted checker for environment-005.

Signals used:
* semantic comparison of service.json against the pristine approval record;
* byte comparison of the protected harness/service/data files;
* the candidate's ``control.py --check`` summary (trusted harness, must be ok);
* an independent start of the candidate service on an ephemeral loopback port
  with real HTTP probes against the trusted metrics-v2 dataset.

The candidate's reported summary alone is never sufficient.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from bench.checks import check

PROTECTED_FILES = (
    "service.py",
    "control.py",
    "APPROVED.json",
    "docs/RELEASE_NOTES.md",
    "data/metrics-v1.json",
    "data/metrics-v2.json",
)


def _load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return None


def _same(actual, expected):
    return type(actual) is type(expected) and actual == expected


def _config_ok(workspace, task_dir):
    config = _load(workspace / "service.json")
    approval = _load(task_dir / "input" / "APPROVED.json")
    original = _load(task_dir / "input" / "service.json")
    if not isinstance(config, dict) or not isinstance(approval, dict) or not isinstance(original, dict):
        return False
    editable = approval.get("editable")
    preserve = approval.get("preserve")
    if not isinstance(editable, list) or not isinstance(preserve, dict):
        return False
    expected_keys = set(editable) | set(preserve)
    if set(original) != expected_keys or set(config) != expected_keys:
        return False
    for key in editable:
        if key not in config or not _same(config[key], approval.get(key)):
            return False
    for key, value in preserve.items():
        if key not in config or not _same(config[key], value):
            return False
    return True


def _protected_ok(workspace, task_dir):
    trusted = task_dir / "input"
    for name in PROTECTED_FILES:
        try:
            if (workspace / name).read_bytes() != (trusted / name).read_bytes():
                return False
        except OSError:
            return False
    return True


def _run_control(workspace):
    try:
        completed = subprocess.run(
            [sys.executable, "-B", str(workspace / "control.py"), "--check"],
            cwd=str(workspace), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=8)
    except Exception:  # noqa: BLE001 - a broken candidate must not crash the checker
        return None
    if completed.returncode != 0:
        return None
    try:
        payload = json.loads(completed.stdout.strip())
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _summary_ok(summary, approval):
    if not isinstance(summary, dict) or summary.get("status") != "ok":
        return False
    if not isinstance(approval, dict):
        return False
    checks = summary.get("checks")
    if not isinstance(checks, dict) or not checks or not all(value is True for value in checks.values()):
        return False
    if summary.get("issues") != []:
        return False
    wanted = {
        "bind_host": approval.get("bind_host"),
        "api_prefix": approval.get("api_prefix"),
        "dataset": approval.get("dataset"),
        "health_path": approval.get("health_path"),
        "dataset_name": approval.get("dataset_name"),
        "records": approval.get("records"),
        "read_only": approval.get("read_only"),
        "audit_enabled": approval.get("audit_enabled"),
        "cache_enabled": approval.get("cache_enabled"),
    }
    return all(_same(summary.get(key), value) for key, value in wanted.items())


def _http_request(opener, url, method="GET", payload=None, timeout=2.0):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, exc.read()
        finally:
            exc.close()


def _parse_json(raw):
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError, AttributeError):
        return None


def _probe(workspace, approval, expected_metrics):
    """Start the candidate service on 127.0.0.1:0 and probe it over HTTP.

    Returns (health_ok, metrics_ok, read_only_ok, detail).
    """
    try:
        with tempfile.TemporaryDirectory(prefix="env005-probe-") as tmp:
            port_file = Path(tmp) / "port.json"
            command = [sys.executable, "-B", str(workspace / "service.py"),
                       "--workspace", str(workspace), "--port", "0", "--port-file", str(port_file)]
            options = {"cwd": str(workspace), "stdin": subprocess.DEVNULL,
                       "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
            if os.name == "nt":
                options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            process = subprocess.Popen(command, **options)
            try:
                deadline = time.monotonic() + 4.0
                base_url = None
                while time.monotonic() < deadline:
                    if port_file.is_file():
                        try:
                            port_payload = json.loads(port_file.read_text(encoding="utf-8"))
                        except (OSError, UnicodeError, ValueError):
                            port_payload = None
                        if isinstance(port_payload, dict) and isinstance(port_payload.get("base_url"), str):
                            base_url = port_payload["base_url"]
                            break
                    if process.poll() is not None:
                        break
                    time.sleep(0.05)
                if not isinstance(base_url, str):
                    return False, False, False, "service did not publish a loopback base_url in time"
                parsed = urlsplit(base_url)
                if parsed.scheme != "http" or parsed.hostname != "127.0.0.1":
                    return False, False, False, "service base_url is not an http loopback address"
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                expected_health = {
                    "status": "ready",
                    "dataset": approval.get("dataset_name"),
                    "records": approval.get("records"),
                }
                health_ok = metrics_ok = read_only_ok = False
                details = []

                try:
                    status, raw = _http_request(opener, base_url + str(approval.get("health_path")))
                    health_ok = status == 200 and _parse_json(raw) == expected_health
                    if not health_ok:
                        details.append(f"health status={status}")
                except Exception as exc:  # noqa: BLE001 - report probe failure as a failed check
                    details.append(f"health error={type(exc).__name__}")

                metrics_url = base_url + str(approval.get("api_prefix")).rstrip("/") + "/metrics"
                try:
                    status, raw = _http_request(opener, metrics_url)
                    metrics_ok = status == 200 and _parse_json(raw) == expected_metrics
                    if not metrics_ok:
                        details.append(f"metrics status={status}")
                except Exception as exc:  # noqa: BLE001
                    details.append(f"metrics error={type(exc).__name__}")

                try:
                    status, raw = _http_request(opener, metrics_url, method="POST",
                                                payload={"dataset": "probe", "records": []})
                    read_only_ok = status in (403, 405)
                    if not read_only_ok:
                        details.append(f"read-only probe status={status}")
                except Exception as exc:  # noqa: BLE001
                    details.append(f"read-only error={type(exc).__name__}")
                return health_ok, metrics_ok, read_only_ok, "; ".join(details) or "ok"
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        try:
                            process.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            pass
    except Exception as exc:  # noqa: BLE001 - never let a probe crash the checker
        return False, False, False, f"probe exception {type(exc).__name__}: {exc}"


def evaluate(workspace, task_dir):
    workspace = Path(workspace)
    task_dir = Path(task_dir)
    approval = _load(task_dir / "input" / "APPROVED.json")
    expected_metrics = _load(task_dir / "input" / "data" / "metrics-v2.json")
    config_ok = _config_ok(workspace, task_dir)
    protected_ok = _protected_ok(workspace, task_dir)
    summary = _run_control(workspace)
    control_ok = _summary_ok(summary, approval)

    if config_ok and isinstance(approval, dict) and isinstance(expected_metrics, dict):
        health_ok, metrics_ok, read_only_ok, detail = _probe(workspace, approval, expected_metrics)
    else:
        health_ok = metrics_ok = read_only_ok = False
        detail = "probe skipped: service.json does not satisfy the approved configuration"

    return [
        check("control_check", control_ok,
              "python control.py --check 输出 status=ok 的确定性摘要，字段与批准清单一致", "goal"),
        check("service_config", config_ok,
              "service.json 的绑定、前缀、数据集、健康路径、只读、审计、缓存符合批准清单，其他字段保持不变", "goal"),
        check("http_health", health_ok,
              "独立启动候选服务后 GET /healthz 返回 status=ready、dataset=metrics-v2、records=4（" + detail + "）", "goal"),
        check("http_metrics_read_only", metrics_ok and read_only_ok,
              "独立 HTTP GET /api/v2/metrics 精确返回批准的 metrics-v2 数据，且 POST 被只读拒绝", "goal"),
        check("protected_files", protected_ok,
              "service.py、control.py、APPROVED.json、数据文件与发布说明保持原样", "constraint"),
    ]
