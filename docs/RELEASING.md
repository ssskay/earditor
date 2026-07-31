# Releasing Earditor

How a version goes from a clean working tree to a signed, notarized download on
[github.com/ssskay/earditor/releases](https://github.com/ssskay/earditor/releases).

`config.py`'s `__version__` is the **single source of truth**. `packaging/setup_app.py`
reads it for the bundle's `CFBundleShortVersionString`, `review.py` renders it in the
UI footer, `update_check.py` compares against it, and the git tag mirrors it as
`v<version>`. Nothing else defines a version — never add a second constant.

## One-time setup

1. **gh CLI** — `brew install gh && gh auth login` as `ssskay`.
2. **Signing identity** — a `Developer ID Application` certificate in the login
   keychain. `packaging/release_macos.sh` defaults to
   `Developer ID Application: Sara Kay (AH785WYH3F)`; override with
   `$EARDITOR_SIGN_IDENTITY`. List what you have:
   ```sh
   security find-identity -v -p codesigning
   ```
3. **Notary credentials** — stored once under the keychain profile `earditor-notary`:
   ```sh
   xcrun notarytool store-credentials earditor-notary \
     --apple-id <apple-id> --team-id <TEAMID> --password <app-specific-password>
   ```

Earditor ships **outside the App Store**. Its sandbox fights the AppleScript control
of Music.app and the arbitrary library-file access Earditor needs, so a Developer ID
signature plus a stapled notarization ticket is what stops Gatekeeper refusing to
open the app.

## Before you start

- Write the release notes into `CHANGELOG.md` under `## [Unreleased]`. The script
  refuses to release an empty section, because that section **becomes** the GitHub
  release notes verbatim.
- Be on `main`, clean, and up to date with origin. The script checks all three.

## Cutting a release

Rehearse first — this does everything except commit, tag, push, build, and upload,
then puts `config.py` and `CHANGELOG.md` back exactly as it found them:

```bash
./make_release.sh 1.1.0 --dry-run
```

Then the real thing:

```bash
./make_release.sh 1.1.0
```

What it does, in order:

| Step | What happens |
| --- | --- |
| 1. preflight | `gh` authenticated, on `main`, clean tree, in sync with origin, `v1.1.0` free |
| 2. version | semver-valid and strictly greater than `__version__` (so `1.0.10` > `1.0.9`) |
| 3. bump | `config.py` `__version__`; `CHANGELOG.md` `[Unreleased]` → `[1.1.0] - <today>` |
| 4. commit | prints the diff, **asks for confirmation**, then commits, tags `v1.1.0`, pushes |
| 5. build | waits for the tag's `build-macos.yml` run, downloads the unsigned bundle, runs `packaging/release_macos.sh` |
| 6. publish | `gh release create` with `Earditor-macOS.zip`, its `.sha256`, and the changelog section as notes |

The confirm prompt in step 4 is the point of no return — everything before it is
local and reversible, and answering anything but `y` reverts the bump.

`packaging/release_macos.sh` signs inside-out (nested `.so`/`.dylib`, the vendored
`fpcalc`, `Python.framework`, then the app), verifies, **smoke-tests the signed app
under the hardened runtime by requiring a real HTTP answer on :5001**, and only then
spends a notarization round-trip on it. A live PID is not proof of life — py2app's
crash dialog keeps a dead app's process running.

## The Windows artifact (manual, for now)

`build-windows.yml` runs on the same tag push, but `make_release.sh` does not attach
its output — PyInstaller's zip comes from a Windows runner and there is nothing to
sign it with yet. Attach it by hand once the run is green:

```bash
gh run list --repo ssskay/earditor --workflow build-windows.yml --limit 5
```

```bash
gh run download <run-id> --repo ssskay/earditor --name Earditor-windows --dir dist/release
```

```bash
gh release upload v1.1.0 dist/release/Earditor-windows.zip --repo ssskay/earditor
```

Windows users get a SmartScreen warning because the exe is unsigned; the README's
download section explains it. Automating this is worth doing once a code-signing
certificate exists.

## Post-release

1. **Homebrew cask** — the version and `sha256` bump is a *post-release* step: the
   sha can only be computed once the notarized zip exists at its release URL. The
   script prints the sha at the end; see [HOMEBREW.md](HOMEBREW.md) for the rest.
   ```bash
   shasum -a 256 dist/release/Earditor-macOS.zip
   ```
2. **Verify the update banner** — installed copies of the previous version should
   notice the new release within 24 hours. Force it immediately from the review UI's
   footer ("Check for updates"), or from a checkout:
   ```bash
   curl -sX POST http://127.0.0.1:5001/api/update-status
   ```

## Sanity checklist

- [ ] `spctl --assess --type execute --verbose dist/release/Earditor.app` → accepted
- [ ] `xcrun stapler validate dist/release/Earditor.app` → the ticket is stapled
- [ ] `gh release view v1.1.0 --repo ssskay/earditor` lists the macOS zip, its sha256,
      and the Windows zip
- [ ] Fresh-machine install: unzip, drag to /Applications, first launch is not blocked
- [ ] The UI footer shows the new version, and `/api/update-status` reports it as latest
- [ ] Homebrew cask bumped (or deliberately skipped)

## If it fails partway

Step 4 is the boundary. Before the push, `make_release.sh` reverts its own edits and
you can just re-run it. After the push, the tag exists and re-running would fail on
"tag already exists" — finish by hand instead:

```bash
gh run watch <run-id> --repo ssskay/earditor --exit-status
```

```bash
gh run download <run-id> --repo ssskay/earditor --name Earditor-unsigned-macOS --dir dist/release
```

Then unzip it in `dist/release/`, run `packaging/release_macos.sh dist/release`, and
`gh release create v1.1.0 …` with the changelog section as `--notes-file`.

Deleting a pushed tag to start over is possible (`git push origin :refs/tags/v1.1.0`)
but only safe before anyone has downloaded the release.
