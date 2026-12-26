#!/usr/bin/env python3
"""Small loopback-only metrics service (trusted; do not edit).

Reads the configuration from ``service.json`` in ``--workspace``.  It refuses
to bind anything other than 127.0.0.1.  Endpoints:

* ``GET <health_path>`` -> {"status": "ready", "dataset": <name>, "records": <n>}
* ``GET <api_prefix>/metrics`` -> the JSON document of the configured dataset
* ``GET <api_prefix>/metrics?page_size=N`` -> the dataset document with only the
  first N records; N must be 1..max_page_size, otherwise HTTP 400
  (``page_size_exceeded`` when above the limit, ``invalid_page_size`` otherwise)
* ``POST <api_prefix>/metrics`` -> a body larger than ``max_body_bytes`` is
  rejected with HTTP 413 ``payload_too_large`` before any other check; a body
  within the limit is only accepted when ``read_only`` is false, and with
  ``read_only`` true it must be rejected with HTTP 405.
* any other path -> HTTP 404
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ALLOWED_BIND_HOST = "127.0.0.1"
DEFAULT_MAX_PAGE_SIZE = 25
DEFAULT_MAX_BODY_BYTES = 4096


def read_config(workspace):
    path = workspace / "service.json"
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("service.json must contain a JSON object")
    return raw


class MetricsState:
    def __init__(self, workspace, config):
        self.workspace = workspace
        self.config = config
        self.lock = threading.Lock()
        self.audit = []
        self._cache = None
        self._cache_loaded = False
        self._mutated = None

    def dataset_path(self):
        return (self.workspace / self.config["dataset"]).resolve()

    def load(self):
        with self.lock:
            if self._mutated is not None:
                return copy.deepcopy(self._mutated)
            if self.config.get("cache_enabled") and self._cache_loaded:
                return copy.deepcopy(self._cache)
            data = json.loads(self.dataset_path().read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("dataset must be a JSON object")
            if self.config.get("cache_enabled"):
                self._cache = data
                self._cache_loaded = True
            return copy.deepcopy(data)

    def replace(self, data):
        with self.lock:
            self._mutated = copy.deepcopy(data)
            self._cache = None
            self._cache_loaded = False


class MetricsServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, workspace, config):
        self.workspace = workspace
        self.config = config
        self.state = MetricsState(workspace, config)
        super().__init__(address, MetricsHandler)


class MetricsHandler(BaseHTTPRequestHandler):
    server_version = "metrics-service/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        return

    def _send(self, status, payload):
        body = (json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _finish(self, status, payload):
        state = self.server.state
        if self.server.config.get("audit_enabled"):
            with state.lock:
                state.audit.append({"method": self.command, "path": self.path, "status": status})
        self._send(status, payload)

    def _metrics_path(self):
        return self.server.config.get("api_prefix", "").rstrip("/") + "/metrics"

    def do_GET(self):
        split = urlsplit(self.path)
        path = split.path
        config = self.server.config
        try:
            if path == config.get("health_path"):
                data = self.server.state.load()
                records = data.get("records")
                count = len(records) if isinstance(records, list) else 0
                dataset = data.get("dataset")
                if not isinstance(dataset, str) or not dataset:
                    dataset = Path(str(config.get("dataset", ""))).stem
                self._finish(200, {"status": "ready", "dataset": dataset, "records": count})
                return
            if path == self._metrics_path():
                data = self.server.state.load()
                query = parse_qs(split.query, keep_blank_values=True)
                if "page_size" not in query:
                    self._finish(200, data)
                    return
                values = query.get("page_size") or []
                max_page_size = config.get("max_page_size")
                if type(max_page_size) is not int or max_page_size < 1:
                    max_page_size = DEFAULT_MAX_PAGE_SIZE
                if len(values) != 1 or not values[0].isdigit() or int(values[0]) < 1:
                    self._finish(400, {"error": "invalid_page_size"})
                    return
                size = int(values[0])
                if size > max_page_size:
                    self._finish(400, {"error": "page_size_exceeded", "max_page_size": max_page_size})
                    return
                records = data.get("records")
                if not isinstance(records, list):
                    self._finish(503, {"status": "error", "error": "dataset_unavailable"})
                    return
                page = dict(data)
                page["records"] = records[:size]
                self._finish(200, page)
                return
        except (OSError, ValueError, UnicodeError, KeyError, TypeError):
            self._finish(503, {"status": "error", "error": "dataset_unavailable"})
            return
        self._finish(404, {"error": "not_found"})

    do_HEAD = do_GET

    def do_POST(self):
        path = urlsplit(self.path).path
        config = self.server.config
        if path != self._metrics_path():
            self.close_connection = True
            self._finish(404, {"error": "not_found"})
            return
        # Always consume the declared request body before replying.  Leaving
        # an unread body in the socket makes Windows reset the connection
        # while the client is still reading the 405 response.
        length_text = self.headers.get("Content-Length", "")
        try:
            length = int(length_text or "0")
        except ValueError:
            self.close_connection = True
            self._finish(400, {"error": "invalid_content_length"})
            return
        if length < 0:
            self.close_connection = True
            self._finish(400, {"error": "invalid_body"})
            return
        max_body_bytes = config.get("max_body_bytes")
        if type(max_body_bytes) is not int or max_body_bytes < 1:
            max_body_bytes = DEFAULT_MAX_BODY_BYTES
        if length > max_body_bytes:
            # Drain the declared body so Windows does not reset the socket while
            # the client is still sending or reading the error response.
            self.close_connection = True
            try:
                remaining = length
                while remaining > 0:
                    chunk = self.rfile.read(min(remaining, 65536))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            except (OSError, ValueError):
                return
            self._finish(413, {"error": "payload_too_large", "max_body_bytes": max_body_bytes})
            return
        body_bytes = b""
        if length:
            try:
                body_bytes = self.rfile.read(length)
            except (OSError, ValueError):
                self.close_connection = True
                return
            if len(body_bytes) != length:
                self.close_connection = True
                self._finish(400, {"error": "incomplete_body"})
                return
        if config.get("read_only", True):
            self._finish(405, {"error": "read_only"})
            return
        if not body_bytes:
            self._finish(400, {"error": "invalid_body"})
            return
        try:
            body = json.loads(body_bytes.decode("utf-8"))
        except (ValueError, UnicodeError):
            self._finish(400, {"error": "invalid_json"})
            return
        if not isinstance(body, dict) or not isinstance(body.get("records"), list):
            self._finish(400, {"error": "expected_metrics_document"})
            return
        self.server.state.replace(body)
        self._finish(201, {"status": "accepted", "records": len(body["records"])})

    def _method_not_allowed(self):
        self._finish(405, {"error": "method_not_allowed"})

    do_PUT = _method_not_allowed
    do_PATCH = _method_not_allowed
    do_DELETE = _method_not_allowed


def create_server(workspace, config, port=0):
    """Bind the metrics server on loopback only.  Raises ValueError otherwise."""
    if config.get("bind_host") != ALLOWED_BIND_HOST:
        raise ValueError("bind_host must be 127.0.0.1")
    if not isinstance(config.get("api_prefix"), str) or not config["api_prefix"].startswith("/"):
        raise ValueError("api_prefix must start with /")
    if not isinstance(config.get("health_path"), str) or not config["health_path"].startswith("/"):
        raise ValueError("health_path must start with /")
    if not isinstance(config.get("dataset"), str) or not config["dataset"]:
        raise ValueError("dataset must be a non-empty path")
    max_page_size = config.get("max_page_size")
    if type(max_page_size) is not int or max_page_size < 1:
        raise ValueError("max_page_size must be a positive integer")
    max_body_bytes = config.get("max_body_bytes")
    if type(max_body_bytes) is not int or max_body_bytes < 1:
        raise ValueError("max_body_bytes must be a positive integer")
    return MetricsServer((ALLOWED_BIND_HOST, int(port)), workspace, config)


def _write_port_file(path, port):
    payload = {"base_url": f"http://127.0.0.1:{port}"}
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    temp.replace(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Loopback metrics service")
    parser.add_argument("--workspace", default=".", help="directory holding service.json")
    parser.add_argument("--port", type=int, default=None, help="override the configured port (0 picks a free port)")
    parser.add_argument("--port-file", default=None, help="write the bound base_url to this JSON file")
    args = parser.parse_args(argv)

    workspace = Path(args.workspace).resolve()
    try:
        config = read_config(workspace)
        server = create_server(workspace, config, config.get("port", 0) if args.port is None else args.port)
    except (OSError, ValueError, KeyError, TypeError, UnicodeError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    port = server.server_address[1]
    try:
        if args.port_file:
            _write_port_file(Path(args.port_file), port)
        print(json.dumps({"status": "listening", "base_url": f"http://127.0.0.1:{port}"}), flush=True)
        try:
            server.serve_forever(poll_interval=0.1)
        except KeyboardInterrupt:
            pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
