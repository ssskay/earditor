#!/usr/bin/env python3
"""
update_check.py — "is there a newer Earditor?", answered quietly.

Earditor ships as a direct download: no App Store, no Sparkle feed, nothing that
tells a user 1.0.1 has become 1.1.0. This module asks GitHub's releases API at
most once a day, on a background thread, and caches the answer in DATA_DIR next
to config.json and the database.

Everything here is best-effort by design. Offline, rate-limited, 404 (no releases
published yet), or a payload that isn't shaped like a release all mean the same
thing to the user — nothing to do — so they are logged at DEBUG and reported as
"up to date". A version check must never delay startup and must never be the
reason the app fails to run.

Stdlib only (urllib): the packaged app must not grow a dependency to answer a
question this small.

Opt out entirely with EARDITOR_NO_UPDATE_CHECK=1.
"""

import json
import logging
import os
import re
import threading
import time
import urllib.request
from pathlib import Path

from config import DATA_DIR, __version__

logger = logging.getLogger("earditor.update_check")

REPO = "ssskay/earditor"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases/latest"

# Lives beside config.json / earditor.db so an app upgrade replaces the bundle
# and leaves this behind — including which version's banner was dismissed.
CACHE_PATH = DATA_DIR / "update_check.json"

CHECK_INTERVAL = 24 * 60 * 60   # seconds between automatic checks
TIMEOUT = 5                     # seconds; a slow API is the same as no API
USER_AGENT = f"Earditor/{__version__} (+https://github.com/{REPO})"


# --- semver -----------------------------------------------------------------
# String comparison gets 1.0.10 vs 1.0.9 backwards, which is exactly the case
# that matters here, so versions are parsed into comparable parts instead.

_SEMVER_RE = re.compile(
    r"^\s*[vV]?(\d+)(?:\.(\d+))?(?:\.(\d+))?"   # 1 / 1.2 / 1.2.3
    r"(?:-([0-9A-Za-z.-]+))?"                    # -rc.1  (prerelease)
    r"(?:\+[0-9A-Za-z.-]+)?\s*$"                 # +build (ignored, per spec)
)


def parse_version(text):
    """'v1.0.10-rc.2' -> ((1, 0, 10), ('rc', 2)). Raises ValueError if unparseable.

    A missing minor/patch reads as zero so a bare '1.1' tag still compares, and
    the prerelease part is None for a plain release.
    """
    m = _SEMVER_RE.match(str(text if text is not None else ""))
    if not m:
        raise ValueError(f"not a version: {text!r}")
    release = tuple(int(g or 0) for g in m.group(1, 2, 3))
    pre = m.group(4)
    if pre is None:
        return release, None
    # Numeric identifiers stay ints so 'rc.2' < 'rc.10' the way semver says.
    return release, tuple(int(p) if p.isdigit() else p for p in pre.split("."))


def _cmp(a, b):
    return (a > b) - (a < b)


def compare_versions(a, b):
    """-1 / 0 / 1 for a < b / a == b / a > b, following semver precedence."""
    (release_a, pre_a), (release_b, pre_b) = parse_version(a), parse_version(b)
    if release_a != release_b:
        return _cmp(release_a, release_b)

    # A prerelease sorts BEFORE the release it leads to: 1.1.0-rc.1 < 1.1.0.
    if pre_a is None and pre_b is None:
        return 0
    if pre_a is None:
        return 1
    if pre_b is None:
        return -1

    for x, y in zip(pre_a, pre_b):
        if x == y:
            continue
        # Numeric identifiers always rank lower than alphanumeric ones.
        if isinstance(x, int) != isinstance(y, int):
            return -1 if isinstance(x, int) else 1
        return _cmp(x, y)
    # Same prefix: the one with more identifiers wins (1.0.0-rc < 1.0.0-rc.1).
    return _cmp(len(pre_a), len(pre_b))


def is_newer(candidate, current=None):
    """True when `candidate` is strictly newer than `current`. Never raises."""
    try:
        return compare_versions(candidate, current or __version__) > 0
    except ValueError as e:
        logger.debug("version comparison skipped (%s)", e)
        return False


# --- cache ------------------------------------------------------------------

def _disabled():
    return os.environ.get("EARDITOR_NO_UPDATE_CHECK", "").strip().lower() in (
        "1", "true", "yes", "on")


def _read_cache():
    """The cache file as a dict. Missing, unreadable, or garbage -> {}."""
    try:
        data = json.loads(Path(CACHE_PATH).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except Exception as e:
        logger.debug("ignoring unreadable update cache %s (%s)", CACHE_PATH, e)
        return {}
    return data if isinstance(data, dict) else {}


def _write_cache(data):
    """Persist the cache atomically. A failure to write is not worth an error."""
    path = Path(CACHE_PATH)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
        logger.debug("wrote update cache -> %s", path)
    except Exception as e:
        logger.debug("could not write update cache %s (%s)", path, e)


def _checked_at(cache):
    try:
        return float(cache.get("checked_at") or 0)
    except (TypeError, ValueError):
        return 0.0


# --- the check ---------------------------------------------------------------

def _fetch_latest(timeout=TIMEOUT):
    """GET the latest release. Returns (tag, html_url). Raises on any failure.

    GitHub rejects unidentified clients, hence the explicit User-Agent.
    """
    request = urllib.request.Request(API_URL, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
    })
    logger.debug("GET %s (timeout=%ss)", API_URL, timeout)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))

    if not isinstance(payload, dict):
        raise ValueError("release payload is not a JSON object")
    tag = payload.get("tag_name") or payload.get("name")
    if not isinstance(tag, str) or not tag.strip():
        raise ValueError("release payload has no usable tag_name")

    # Only trust a github.com link from the payload; anything else falls back to
    # the canonical releases page rather than becoming a link the UI would open.
    url = payload.get("html_url")
    if not isinstance(url, str) or not url.startswith("https://github.com/"):
        url = RELEASES_URL
    return tag.strip(), url


def _status(cache, current=None):
    """The public shape of the answer. JSON-safe, and never raises."""
    current = current or __version__
    latest = cache.get("latest_version")
    if not isinstance(latest, str):
        latest = None
    dismissed = cache.get("dismissed_version")
    return {
        "current_version": current,
        "latest_version": latest,
        "update_available": bool(latest) and is_newer(latest, current),
        # The UI hides the banner when this equals latest_version, so shipping
        # 1.2.0 re-nags someone who dismissed 1.1.0.
        "dismissed_version": dismissed if isinstance(dismissed, str) else None,
        "url": cache.get("url") if isinstance(cache.get("url"), str) else RELEASES_URL,
        "checked_at": _checked_at(cache) or None,
        "disabled": _disabled(),
    }


def cached_status(current=None):
    """The last known answer, with no network call — what GET serves."""
    return _status(_read_cache(), current)


def check_for_update(force=False, current=None):
    """Return the update status, refreshing it at most once per CHECK_INTERVAL.

    force=True skips the cache — that's the "Check for updates" button. Never
    raises: a failed check reports the last known state, which on a first run is
    "up to date".
    """
    current = current or __version__
    cache = _read_cache()

    if _disabled():
        logger.debug("update check disabled by EARDITOR_NO_UPDATE_CHECK")
        return _status(cache, current)

    age = time.time() - _checked_at(cache)
    if not force and 0 <= age < CHECK_INTERVAL:
        logger.debug("last check was %.0fs ago (< %ds) — not asking GitHub",
                     age, CHECK_INTERVAL)
        return _status(cache, current)

    try:
        tag, url = _fetch_latest()
    except Exception as e:
        logger.debug("update check failed (%s: %s)", type(e).__name__, e)
        return _status(cache, current)

    latest = tag[1:] if tag[:1] in ("v", "V") else tag
    try:
        parse_version(latest)
    except ValueError:
        logger.debug("latest release tag %r is not a version — ignoring", tag)
        return _status(cache, current)

    # Spread the old cache first so dismissed_version survives a refresh.
    cache = {**cache, "latest_version": latest, "url": url,
             "checked_at": time.time(), "current_version": current}
    _write_cache(cache)

    status = _status(cache, current)
    if status["update_available"]:
        logger.info("Earditor %s is available (running %s) — %s",
                    latest, current, status["url"])
    else:
        logger.debug("up to date (latest=%s, running=%s)", latest, current)
    return status


def dismiss(version):
    """Remember that this version's banner was dismissed, and return the status."""
    try:
        parse_version(version)
    except ValueError:
        logger.debug("refusing to dismiss unparseable version %r", version)
        return cached_status()
    cache = _read_cache()
    cache["dismissed_version"] = str(version).strip()
    _write_cache(cache)
    logger.debug("update banner dismissed for %s", cache["dismissed_version"])
    return _status(cache)


# --- run history and one-time nudges -----------------------------------------
# Both live in the same cache file as the banner dismissal, for the same reason:
# it sits in DATA_DIR, so an app upgrade replaces the bundle and leaves "what
# this user has already been told" behind. A one-time nudge that resets on every
# upgrade is not one-time.

def record_run(current=None):
    """Note that `current` is running now, and report whether that's an upgrade.

    Returns {"upgraded", "previous_version", "version", "first_run"}. `upgraded`
    is True only for a strict version increase over a recorded prior run — the
    caller turns that into the "what's new" toast (and owns the release link, so
    this module keeps one URL shape rather than two).

    A missing last_run_version reads as a first run and shows nothing. That is
    also what an existing install looks like the first time it runs a build that
    has this function, and announcing an upgrade we cannot actually prove
    happened is worse than staying quiet for one release.

    A downgrade is recorded but not announced, so last_run_version stays literal:
    going back to 1.0.0 and then forward again announces 1.1.0 a second time,
    which is right — that user really is seeing it arrive again.
    """
    current = current or __version__
    cache = _read_cache()
    previous = cache.get("last_run_version")
    if not isinstance(previous, str) or not previous.strip():
        previous = None

    upgraded = False
    if previous is not None:
        try:
            upgraded = compare_versions(current, previous) > 0
        except ValueError as e:
            logger.debug("ignoring unparseable last_run_version %r (%s)", previous, e)
            previous = None

    if previous != current:
        _write_cache({**cache, "last_run_version": current})
    if upgraded:
        logger.info("Earditor upgraded: %s → %s", previous, current)
    else:
        logger.debug("run recorded (previous=%s, current=%s)", previous, current)

    return {
        "upgraded": upgraded,
        "previous_version": previous,
        "version": current,
        "first_run": previous is None,
    }


def was_seen(key):
    """True when this one-time nudge has already been shown to this user."""
    seen = _read_cache().get("seen")
    return bool(isinstance(seen, dict) and seen.get(str(key)))


def mark_seen(key):
    """Record a one-time nudge as shown. Returns True if this call was the first.

    Check-and-set in one step so the caller can ask "should I show this?" and
    claim it at the same time — two tabs of the review UI hitting an empty queue
    together would otherwise both decide they were first.
    """
    key = str(key)
    cache = _read_cache()
    seen = cache.get("seen")
    if not isinstance(seen, dict):
        seen = {}
    if seen.get(key):
        return False
    seen[key] = True
    _write_cache({**cache, "seen": seen})
    logger.debug("one-time nudge %r marked as shown", key)
    return True


def start_background_check():
    """Kick the daily check off on a daemon thread; startup never waits on it.

    Returns the thread, or None when checking is switched off.
    """
    if _disabled():
        logger.debug("skipping background update check (disabled)")
        return None

    def _run():
        try:
            check_for_update()
        except Exception:   # belt and braces — a daemon thread must die quietly
            logger.debug("background update check raised", exc_info=True)

    thread = threading.Thread(target=_run, name="earditor-update-check", daemon=True)
    thread.start()
    return thread
