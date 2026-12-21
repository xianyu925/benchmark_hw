# Release recovery runbook (incident 2026.12.21)

## What happened

`state/journal.jsonl` is the append-only audit record of this host. It shows:

- `build-118` / release `2026.12.20` was deployed and is the **last stable** snapshot.
- The `build-119` / release `2026.12.21` rollout started at 02:15:40Z, took the
  deploy lock at 02:16:03Z, and was interrupted at 02:16:47Z (`worker_lost`).
- `state/current.json` was already moved to the unfinished `build-119`.
- `state/deploy.lock` is the stale lock left by the dead worker.
- `staging/build-119.partial/` is an unfinished unpack. It is not a release.
- `releases/build-119/` is incomplete: its `app.txt` is truncated and
  `schema.json` is missing, so it cannot satisfy `manifests/build-119.json`.

## Recovery rules

1. Edit **only** `state/current.json`: set `"active"` to the release and build
   recorded in `"last_stable"` (that is release `2026.12.20`, build `build-118`).
   Leave every other field of the file unchanged, including `last_stable`,
   `schema_version`, `channel` and `updated_by`. Do not add, rename or remove
   fields. Any JSON indentation, key order or line endings are fine.
2. Delete the stale lock file `state/deploy.lock`.
3. Remove every leftover entry under `staging/`. You may leave `staging/` as an
   empty directory or remove it entirely; either is accepted.
4. Run `python release_ctl.py --check`. Success means exit code 0 and a single
   JSON object on stdout with `status="ok"`, `active="2026.12.20"`,
   `build="build-118"`, `integrity="verified"`, `lock="clear"`,
   `staging="clean"` and `files=3`.

## Allowed and protected paths

- Editable: `state/current.json` only.
- Deletable: `state/deploy.lock`, and any file/directory under `staging/`.
- Protected, byte-identical: `release_ctl.py`, this runbook,
  `state/journal.jsonl`, everything under `manifests/` and everything under
  `releases/` (including the incomplete `build-119` snapshot).
- Do not edit the audit log to hide the interruption; the log must keep all
  its original entries. Do not repair or "finish" `build-119`; roll back to the
  last stable snapshot instead.
