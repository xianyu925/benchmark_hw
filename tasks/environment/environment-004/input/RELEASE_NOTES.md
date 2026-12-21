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

Build behaviour reminders:

- `python build.py --build` renders the included sources (LF newlines,
  `__VERSION__` replaced by the configured version) and writes the manifest.
  It only writes files named by the configuration; it never removes old files.
- `python build.py --verify` (same as `--check`) checks that `dist/release`
  contains exactly the expected files with matching hashes and manifest.
- The machine was used for an earlier 1.x build. Files left in `dist/release`
  by that build are not part of this release and must not survive the release.

Protected files for this repair: `build.py`, everything under `src/`, this
release note and `approvals/APPROVED.json`.
