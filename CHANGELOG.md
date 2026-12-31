# Changelog

All notable changes to Earditor are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
Earditor adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

`make_release.sh` promotes whatever is under **Unreleased** into a dated version
section, so keep writing entries there as you go — the release notes on GitHub
are that section, verbatim.

## [Unreleased]

## [1.1.0] - 2026-12-31

**If you have used Earditor 1.0.0 on MP3 files, please update before tagging more.**
That version erased tags it wasn't asked to change. Updating stops it happening again,
but it can't bring back tags that are already gone, because Earditor kept no copy of them.
To recover them, restore the files from a backup.

### Fixed

- **MP3 tags are no longer erased.** Accepting a match used to clear the whole tag, then
  write back only title, artist, album, grouping and cover art. Album artist, genre, year,
  track number, lyrics and comments were lost. Now only the fields you accept change.
  This affected macOS and Windows. M4A and FLAC files were not affected.
- The app no longer fails to open on networks with slow DNS. It was looking up this
  computer's own name at startup and giving up after 10 seconds.
- Accepting a song that is already in your Music library no longer adds it again, which
  could leave one file listed twice. If Music can't be read, nothing is added.
- Accepting a song a second time no longer repeats it in the Earditor playlist.
- Undo no longer picks one at random when two songs share a title and artist.
- `refresh_artwork.py --files` can find songs in Music again.
- Links to GitHub and YouTube now open in your browser. In the app they used to replace
  the review screen, with no way back.

### Added

- Update check: once a day, Earditor asks GitHub whether a newer version exists and shows
  a banner if so. You can dismiss it, check by hand from the footer, or turn it off with
  `EARDITOR_NO_UPDATE_CHECK=1`.
- "Report a Bug" opens a GitHub issue with your app version, system and Python version
  filled in. File paths are left out.
- "Copy diagnostics" (click the version in the footer) and "Reveal logs".
- A Mac app menu with Check for Updates, View on GitHub and Report a Bug.
- A note after an upgrade linking to what changed, and a one-time line about starring the
  project once you finish a review queue.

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

[Unreleased]: https://github.com/ssskay/earditor/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/ssskay/earditor/releases/tag/v1.1.0
[1.0.1]: https://github.com/ssskay/earditor/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/ssskay/earditor/releases/tag/v1.0.0
