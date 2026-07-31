#!/usr/bin/env bash
#
# make_release.sh — cut an Earditor release.
#
#   ./make_release.sh 1.1.0            # the real thing
#   ./make_release.sh 1.1.0 --dry-run  # everything except commit/tag/push/upload
#
# The ritual, in order:
#   1. preflight   — clean tree, right branch, gh authenticated, tag is free
#   2. version     — validate semver, require it to be greater than __version__
#   3. bump        — config.py __version__, CHANGELOG.md Unreleased -> [x.y.z]
#   4. commit      — commit, tag v<version>, push (after one confirm prompt)
#   5. build       — wait for the tag's macOS CI run, fetch its unsigned bundle,
#                    then packaging/release_macos.sh signs + notarizes + staples
#   6. publish     — gh release create, with the changelog section as the notes
#
# config.py's __version__ is the single source of truth. setup_app.py, the review
# UI footer, and the git tag all read or mirror it; nothing else defines a version.
#
# Prerequisites (one-time — see docs/RELEASING.md):
#   - gh CLI, authenticated as ssskay
#   - Developer ID Application certificate in the login keychain
#   - notarytool credentials stored under the profile "earditor-notary"
#
# The Windows artifact is NOT attached by this script. Grab it from the same
# tag's build-windows.yml run and upload it — docs/RELEASING.md has the command.

set -euo pipefail

REPO="ssskay/earditor"
RELEASE_BRANCH="main"
WORKFLOW="build-macos.yml"
ARTIFACT="Earditor-unsigned-macOS"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKDIR="$ROOT/dist/release"
ZIP="$WORKDIR/Earditor-macOS.zip"

DRY_RUN=0
NEW_VERSION=""

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help) sed -n '2,28p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) echo "Unknown flag: $arg" >&2; exit 1 ;;
    *)
      [ -z "$NEW_VERSION" ] || { echo "Give exactly one version." >&2; exit 1; }
      NEW_VERSION="$arg" ;;
  esac
done

step() { echo; echo "== $* =="; }
die()  { echo "ERROR: $*" >&2; exit 1; }
run()  {  # do it for real, or narrate it in a dry run
  if [ "$DRY_RUN" = 1 ]; then echo "   [dry-run] would run: $*"; else "$@"; fi
}

[ -n "$NEW_VERSION" ] || die "Usage: $0 <version> [--dry-run]   e.g. $0 1.1.0"
cd "$ROOT"

TAG="v$NEW_VERSION"
[ "$DRY_RUN" = 1 ] && echo "*** DRY RUN — nothing is committed, tagged, pushed, built, or uploaded ***"

# --- 1. preflight -----------------------------------------------------------
step "1/6 preflight"

command -v gh >/dev/null || die "gh CLI not found (brew install gh && gh auth login)"
command -v python3 >/dev/null || die "python3 not found"
gh auth status >/dev/null 2>&1 || die "gh is not authenticated (gh auth login)"
echo "   gh: authenticated"

BRANCH="$(git rev-parse --abbrev-ref HEAD)"
[ "$BRANCH" = "$RELEASE_BRANCH" ] || die "on branch '$BRANCH', releases are cut from '$RELEASE_BRANCH'"
echo "   branch: $BRANCH"

git diff --quiet && git diff --cached --quiet \
  || die "working tree is dirty — commit or stash first, the release commit must contain only the bump"
echo "   working tree: clean"

git fetch --quiet origin "$RELEASE_BRANCH" --tags
if [ -n "$(git rev-list "HEAD..origin/$RELEASE_BRANCH" 2>/dev/null)" ]; then
  die "origin/$RELEASE_BRANCH has commits you don't — git pull first"
fi
git rev-parse -q --verify "refs/tags/$TAG" >/dev/null && die "tag $TAG already exists"
echo "   tag $TAG: free"

[ -f "$ROOT/packaging/release_macos.sh" ] || die "missing packaging/release_macos.sh"
[ -f "$ROOT/CHANGELOG.md" ] || die "missing CHANGELOG.md"

# --- 2. version -------------------------------------------------------------
step "2/6 version"

CURRENT_VERSION="$(python3 -c 'import config; print(config.__version__)')"
echo "   current: $CURRENT_VERSION"
echo "   new:     $NEW_VERSION"

# Reuse update_check's parser so the release and the update banner agree on what
# "newer" means — including 1.0.10 > 1.0.9 and rc tags sorting below the release.
python3 - "$CURRENT_VERSION" "$NEW_VERSION" <<'PY' || exit 1
import re
import sys
import update_check

current, new = sys.argv[1], sys.argv[2]
if new.startswith(("v", "V")):
    sys.exit(f"ERROR: pass the bare version, not the tag — {new[1:]!r}, not {new!r}")
# Stricter than update_check.parse_version, which has to tolerate whatever tag
# GitHub hands back. A version we PUBLISH is always full MAJOR.MINOR.PATCH.
if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", new):
    sys.exit(f"ERROR: {new!r} is not a semantic version (expected MAJOR.MINOR.PATCH)")
if update_check.compare_versions(new, current) <= 0:
    sys.exit(f"ERROR: {new} is not greater than the current {current}")
PY
echo "   valid semver, greater than current"

# --- 3. bump ----------------------------------------------------------------
step "3/6 bump config.py + CHANGELOG.md"

NOTES_FILE="$(mktemp -t earditor-release-notes)"
BACKUP_DIR="$(mktemp -d -t earditor-release-backup)"
trap 'rm -rf "$NOTES_FILE" "$BACKUP_DIR"' EXIT

# Snapshot before editing, and restore from the copies rather than from git:
# a first-ever CHANGELOG.md is untracked, and `git checkout --` cannot undo that.
cp config.py CHANGELOG.md "$BACKUP_DIR/"
restore_bump() { cp "$BACKUP_DIR/config.py" "$BACKUP_DIR/CHANGELOG.md" "$ROOT/"; }

python3 - "$NEW_VERSION" "$NOTES_FILE" <<'PY' || exit 1
"""Rewrite config.py's __version__ and promote CHANGELOG's Unreleased section.

Also writes the new section's body to NOTES_FILE — the GitHub release notes are
the changelog, so the two can never drift.

Both files are validated before either is written: a missing Unreleased section
must not leave config.py bumped behind a failure.
"""
import datetime
import re
import sys
from pathlib import Path

version, notes_path = sys.argv[1], Path(sys.argv[2])
today = datetime.date.today().isoformat()

config_py = Path("config.py")
source = config_py.read_text(encoding="utf-8")
bumped, n = re.subn(r'^__version__ = "[^"]*"$',
                    f'__version__ = "{version}"', source, count=1, flags=re.M)
if n != 1:
    sys.exit("ERROR: could not find a single __version__ = \"...\" line in config.py")

changelog = Path("CHANGELOG.md")
text = changelog.read_text(encoding="utf-8")
match = re.search(r"^## \[Unreleased\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.M | re.S)
if not match:
    sys.exit("ERROR: CHANGELOG.md has no '## [Unreleased]' section")

body = match.group(1).strip()
if not body:
    sys.exit("ERROR: CHANGELOG.md's Unreleased section is empty — write the release "
             "notes before cutting the release; they ARE the GitHub release notes")

config_py.write_text(bumped, encoding="utf-8")
print(f"   config.py: __version__ = \"{version}\"")
notes_path.write_text(body + "\n", encoding="utf-8")

text = (text[:match.start()]
        + f"## [Unreleased]\n\n## [{version}] - {today}\n\n{body}\n\n"
        + text[match.end():])

# Keep the Keep-a-Changelog link refs at the foot of the file honest.
text = re.sub(r"^\[Unreleased\]: .*$",
              f"[Unreleased]: https://github.com/ssskay/earditor/compare/v{version}...HEAD\n"
              f"[{version}]: https://github.com/ssskay/earditor/releases/tag/v{version}",
              text, count=1, flags=re.M)
changelog.write_text(text, encoding="utf-8")
print(f"   CHANGELOG.md: Unreleased -> [{version}] - {today}")
PY

echo
echo "--- release notes for $TAG ---"
cat "$NOTES_FILE"
echo "------------------------------"

# --- 4. commit, tag, push ---------------------------------------------------
step "4/6 commit, tag, push"

git --no-pager diff --stat -- config.py CHANGELOG.md

if [ "$DRY_RUN" = 1 ]; then
  echo
  echo "   [dry-run] reverting the bump so the tree stays clean"
  restore_bump
  echo
  echo "Dry run complete. The real run would now: commit, tag $TAG, push, wait for"
  echo "the macOS CI build, sign + notarize it, and publish the GitHub release."
  exit 0
fi

echo
read -r -p "Push $TAG to $REPO and publish a release? [y/N] " reply
case "$reply" in
  y|Y|yes|YES) ;;
  *) echo "Aborted — reverting the bump."; restore_bump; exit 1 ;;
esac

run git add config.py CHANGELOG.md
run git commit -m "release: $TAG"
run git tag -a "$TAG" -m "Earditor $TAG"
run git push origin "$RELEASE_BRANCH" "$TAG"
echo "   pushed $RELEASE_BRANCH and $TAG"

# --- 5. build: CI bundle -> signed, notarized zip ---------------------------
step "5/6 macOS build (CI artifact -> signed + notarized)"

echo "   waiting for $WORKFLOW to start for $TAG..."
RUN_ID=""
for _ in $(seq 1 30); do
  RUN_ID="$(gh run list --repo "$REPO" --workflow "$WORKFLOW" --limit 20 \
              --json databaseId,headBranch \
              --jq "[.[] | select(.headBranch == \"$TAG\")] | first | .databaseId" 2>/dev/null || true)"
  [ -n "$RUN_ID" ] && [ "$RUN_ID" != "null" ] && break
  sleep 10
done
[ -n "$RUN_ID" ] && [ "$RUN_ID" != "null" ] \
  || die "no $WORKFLOW run appeared for $TAG — check https://github.com/$REPO/actions"

echo "   run $RUN_ID — watching (this takes a few minutes)"
gh run watch "$RUN_ID" --repo "$REPO" --exit-status \
  || die "the macOS build failed — fix it, then re-run from step 5 (docs/RELEASING.md)"

rm -rf "$WORKDIR"
mkdir -p "$WORKDIR"
gh run download "$RUN_ID" --repo "$REPO" --name "$ARTIFACT" --dir "$WORKDIR"
( cd "$WORKDIR" && unzip -q "$ARTIFACT.zip" && rm -f "$ARTIFACT.zip" )
[ -d "$WORKDIR/Earditor.app" ] || die "the artifact did not contain Earditor.app"
echo "   unpacked $WORKDIR/Earditor.app"

# Signs inside-out, verifies, smoke-tests under the hardened runtime, notarizes,
# staples, and re-zips. It exits non-zero on any of those failing.
"$ROOT/packaging/release_macos.sh" "$WORKDIR"
[ -f "$ZIP" ] || die "release_macos.sh produced no $ZIP"

shasum -a 256 "$ZIP" | tee "$ZIP.sha256"

# --- 6. publish -------------------------------------------------------------
step "6/6 publishing the GitHub release"

gh release create "$TAG" --repo "$REPO" \
  --title "Earditor $TAG" \
  --notes-file "$NOTES_FILE" \
  "$ZIP" "$ZIP.sha256"

echo
echo "Released: https://github.com/$REPO/releases/tag/$TAG"
echo
echo "Post-release, by hand (docs/RELEASING.md):"
echo "  1. Windows artifact — build-windows.yml ran on the same tag:"
echo "       gh run download <run-id> --repo $REPO --name Earditor-windows --dir dist/release"
echo "       gh release upload $TAG dist/release/Earditor-windows.zip --repo $REPO"
echo "  2. Homebrew cask bump (docs/HOMEBREW.md) — version $NEW_VERSION, sha256:"
echo "       $(shasum -a 256 "$ZIP" | cut -d' ' -f1)"
