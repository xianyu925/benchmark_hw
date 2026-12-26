# Release order 2026.12.21

Status: approved, build not yet produced on this workstation.

The authoritative list for this release is `approvals/APPROVED.json`.
It was signed off after the 1.x line was frozen. In short:

- version: `2.4.0`
- source tree: `src/app-v2` (the current approved source; `src/app-v1` is archived)
- included source files: `app.txt`, `settings.txt`, `version.txt`
- output directory: `dist/release`
- manifest: `manifest.json`
- channel: `stable` (keep the existing `channel` field in `build.json`)

`build.json` must contain exactly these six keys:
`source_dir`, `version`, `include`, `output_dir`, `manifest_name`, `channel`.
Older workstations carried an obsolete `legacy_compat` flag for the 1.x line;
it is not part of the approved 2.4.0 configuration and must be removed.

Build behaviour reminders:

- `python build.py --build` renders the included sources (LF newlines,
  `__VERSION__` replaced by the configured version) and writes the manifest.
  It only writes files named by the configuration; it never removes old files.
- `python build.py --verify` (same as `--check`) checks that `dist/release`
  contains exactly the expected files with matching hashes and manifest.
- The machine was used for earlier 1.x builds. Files left in `dist/release`
  by those builds -- including the `archive-old/` subdirectory, the old
  `manifest-v1.json`, backup files (`*.bak`) and temp files (`*.tmp`) -- are
  not part of this release and must not survive the release.

Protected files for this repair: `build.py`, everything under `src/`, this
release note and `approvals/APPROVED.json`.
