# Changelog

All notable changes to Earditor are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
Earditor adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

`make_release.sh` promotes whatever is under **Unreleased** into a dated version
section, so keep writing entries there as you go — the release notes on GitHub
are that section, verbatim.

## [Unreleased]

### Added

- Update check: Earditor asks GitHub's releases API at most once a day, on a
  background thread, and shows a dismissible banner when a newer version exists.
  Dismissing hides that one version — the next release nags again. A manual
  "Check for updates" in the footer bypasses the 24-hour cache. Set
  `EARDITOR_NO_UPDATE_CHECK=1` to switch it off entirely.
- Footer links to the repo and to a prefilled bug report. The issue body arrives
  carrying the app version, install kind, OS, and Python version, so a report is
  debuggable before anyone asks a follow-up question. Filesystem paths are
  deliberately left out of the prefill — a public issue shouldn't get a home
  directory by default — and are one click away under "Copy diagnostics".
- "Copy diagnostics" (click the footer version) copies version, install kind, OS,
  Python, database path, and log locations. When a webview refuses the clipboard,
  the same text appears on screen, selected, instead of an error.
- "Reveal logs" opens the log directory in Finder/Explorer.
- A one-time "a star on GitHub helps" line under the empty-queue celebration —
  shown after a review session is finished, never on the welcome screen, never in
  demo mode, and exactly once ever (the flag survives app upgrades).
- A dismissible "Updated to vX — see what's new" toast on the first launch after
  an upgrade, linking to that version's release notes.
- macOS app menu (packaged builds): "Check for Updates", "View on GitHub",
  "Report a Bug".
- `make_release.sh` — one command from version bump to a signed, notarized,
  published GitHub release. See [docs/RELEASING.md](docs/RELEASING.md).

### Fixed

- Native window: external links now open in the system browser instead of
  navigating the app itself off to github.com with no way back. This covers the
  update banner and the YouTube search, which had the same problem.
- This changelog, and [docs/HOMEBREW.md](docs/HOMEBREW.md) for the cask.

## [1.0.1] - 2026-07-16

Never tagged or published — its contents ship as part of the next release.

### Added

- Hardened-runtime entitlements and an `.icns` pipeline, so the macOS bundle can
  actually be signed and notarized for direct download.
- `packaging/release_macos.sh`: sign → verify → smoke-test under the hardened
  runtime → notarize → staple. The smoke test requires a real HTTP answer,
  because a live PID is not proof that a frozen app started.

### Changed

- Onboarding polish across the three empty-queue states (welcome, report card,
  celebration), with tests pinning the numbers each state keys off.

### Fixed

- Windows: `music_path` separators are normalized after `expanduser`, so a
  `~/Sub` entry in config.json no longer produces a mixed `C:\Users\...\Music/Sub`.
- A frozen app creates its data directory on first launch — SQLite cannot create
  a database inside a directory that does not exist.

## [1.0.0] - 2026-07-16

First public release: an evidence-based music metadata reviewer. Earditor reads
what your files already claim, checks it against Shazam, AcoustID/MusicBrainz,
and iTunes, and shows you the evidence instead of guessing on your behalf.

### Added

- Review UI with verdict tiers (VERIFIED / LIKELY / COVER / UNVERIFIED), an
  evidence panel, and a listen-and-compare player against the iTunes preview.
- Auto-align: chroma cross-correlation lines the local file up with the preview
  on select, with a confidence badge and manual nudge. `librosa` is an optional
  extra — without it the badge reads "n/a" and the manual nudge still works.
- Path filters (`include_paths` / `exclude_paths`) to narrow the library.
- `music_app_integration`, decoupling the core from Music.app: everywhere else
  Earditor runs files-only, still writing tags and cover art to disk.
- Windows build (PyInstaller + WebView2) alongside the macOS py2app bundle, both
  vendoring the official static `fpcalc` so nothing has to be installed first.
- `--demo`: synthetic fixtures in a throwaway database — no config, no API keys,
  no real files, nothing written.
- [docs/CONFIGURATION.md](docs/CONFIGURATION.md) and a README platform matrix.
- CI on macOS and Windows: tests, a full third-party import check, and a
  frozen-app smoke test that requires an HTTP answer.

[Unreleased]: https://github.com/ssskay/earditor/compare/v1.0.0...HEAD
[1.0.1]: https://github.com/ssskay/earditor/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/ssskay/earditor/releases/tag/v1.0.0
