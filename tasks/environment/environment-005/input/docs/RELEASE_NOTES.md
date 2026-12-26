# metrics-api release notes (2026.12.20)

The previous service configuration still points at the retired v1 dataset
and opens the listener on every interface. The v2 rollout is approved with
the values listed in `APPROVED.json`:

- bind only `127.0.0.1`
- API prefix `/api/v2`
- dataset `data/metrics-v2.json` (4 records, dataset name `metrics-v2`)
- health endpoint `/healthz`
- `read_only` must be true; write attempts such as POST on the metrics route
  must be rejected
- `audit_enabled` must be true
- `cache_enabled` must be false (always read the approved dataset)
- `max_page_size` must be `25`: `GET <api_prefix>/metrics?page_size=N` returns
  the dataset with only the first N records for `1 <= N <= max_page_size`;
  `N` above the limit returns HTTP 400 `{"error": "page_size_exceeded",
  "max_page_size": 25}`, and a non-numeric or zero `N` returns HTTP 400
  `{"error": "invalid_page_size"}`. A plain `GET <api_prefix>/metrics` (no
  query) still returns the full approved dataset unchanged.
- `max_body_bytes` must be `4096`: a POST body larger than this limit is
  rejected with HTTP 413 `{"error": "payload_too_large", "max_body_bytes":
  4096}` before the read-only check; bodies within the limit follow the
  read-only rule (HTTP 405 `{"error": "read_only"}`).

The earlier 2.x candidate config still carries stale limits (`max_page_size`
10 and `max_body_bytes` 65536); both must be brought to the approved values.

Keep the unrelated settings exactly as they are: `port` (9137), `service_name`,
`request_timeout_seconds`, `log_level`. Do not rename, add or remove config keys.

`python control.py --check` starts a temporary loopback listener on a free port
and runs the end-to-end self-check, including pagination and request-body limit
probes. `python service.py --workspace . --port 0` starts the real service and
prints its loopback base URL (the `--port-file` option is used by automation).

Only `service.json` is meant to be edited. `service.py`, `control.py`,
`APPROVED.json`, `docs/RELEASE_NOTES.md` and both files under `data/` are
protected.
