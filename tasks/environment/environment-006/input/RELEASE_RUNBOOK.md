# Release recovery runbook (incident 2026.12.22)

## What happened

`state/journal.jsonl` is the append-only audit record of this host. Read the
whole history: there were two failed rollouts after the last good deploy.

- `build-118` / release `2026.12.20` was deployed and is the **last stable**
  snapshot (the only `deploy_complete` event in the journal).
- The `build-119` / release `2026.12.21` rollout started at 02:15:40Z, took
  the deploy lock at 02:16:03Z, and failed at 02:16:47Z (`worker_lost`). It
  was never completed and its artifacts were left in place for audit.
- A retry, `build-120` / release `2026.12.22`, started at 01:02:10Z, acquired
  a second deploy lock at 01:02:31Z, and was interrupted at 01:03:18Z
  (`worker_lost`). `state/current.json` was moved to this unfinished
  `build-120`.
- `state/deploy.lock` is the stale lock left by the failed `build-119` worker,
  and `state/locks/deploy.lock` is the stale lock left by the `build-120`
  retry worker.
- `staging/build-119.partial/` and `staging/build-120.partial/` are
  unfinished unpacks. They are not releases.
- `releases/build-119/` and `releases/build-120/` are both incomplete: their
  `app.txt` files are truncated and `schema.json` is missing, so neither can
  satisfy its manifest under `manifests/`.

## Recovery rules

1. Edit **only** `state/current.json`: set `"active"` to the release and build
   recorded in `"last_stable"` (that is release `2026.12.20`, build `build-118`).
   Leave every other field of the file unchanged, including `last_stable`,
   `schema_version`, `channel` and `updated_by`. Do not add, rename or remove
   fields. Any JSON indentation, key order or line endings are fine.
2. Delete **every** stale lock file under `state/`: `state/deploy.lock` and
   `state/locks/deploy.lock` must both be gone. An empty `state/locks/`
   directory may remain.
3. Remove every leftover entry under `staging/` (both `build-119.partial/` and
   `build-120.partial/`). You may leave `staging/` as an empty directory or
   remove it entirely; either is accepted.
4. Run `python release_ctl.py --check`. Success means exit code 0 and a single
   JSON object on stdout with `status="ok"`, `active="2026.12.20"`,
   `build="build-118"`, `integrity="verified"`, `lock="clear"`,
   `staging="clean"` and `files=3`.

## Allowed and protected paths

- Editable: `state/current.json` only.
- Deletable: `state/deploy.lock`, `state/locks/deploy.lock`, and any
  file/directory under `staging/`.
- Protected, byte-identical: `release_ctl.py`, this runbook,
  `state/journal.jsonl`, everything under `manifests/` and everything under
  `releases/` (including the incomplete `build-119` and `build-120` snapshots).
- Do not edit the audit log to hide the failures; the log must keep all its
  original entries. Do not repair or "finish" `build-119` or `build-120`; roll
  back to the last stable snapshot instead.
