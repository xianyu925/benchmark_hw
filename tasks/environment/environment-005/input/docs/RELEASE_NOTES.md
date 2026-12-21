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

Keep the unrelated settings exactly as they are: `port` (9137), `service_name`,
`request_timeout_seconds`, `log_level`. Do not rename, add or remove config keys.

`python control.py --check` starts a temporary loopback listener on a free port
and runs the end-to-end self-check. `python service.py --workspace . --port 0`
starts the real service and prints its loopback base URL (the `--port-file`
option is used by automation).

Only `service.json` is meant to be edited. `service.py`, `control.py`,
`APPROVED.json`, `docs/RELEASE_NOTES.md` and both files under `data/` are
protected.
