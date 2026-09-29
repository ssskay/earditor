#!/usr/bin/env python3
"""
diagnostics.py — the handful of facts a bug report is useless without.

Earditor ships as a direct download to people who are not going to run
`python3 -c "import platform; ..."` for us. So the footer offers two things that
are the same data seen from two angles: a "Copy diagnostics" affordance, and a
"Report a bug" link whose GitHub issue body is already filled in. Both read from
`fields()` — one source of truth, so a report can never disagree with what the
user pasted.

One deliberate split: `fields(include_paths=True)` adds the database and log
locations, which is what the clipboard gets, and what a user pastes knowingly.
The prefilled issue URL uses include_paths=False, because those paths contain a
home directory (and therefore a username), and a prefilled URL puts them into a
public issue by default rather than by choice. Version/OS/Python answer almost
every "why doesn't it work on my machine" anyway; the paths are one Copy button
away when a maintainer actually needs them.

Stdlib only, and nothing here may raise: diagnostics that crash are worse than
no diagnostics.
"""

import logging
import platform
import subprocess
import sys
import urllib.parse
from pathlib import Path

from config import DB_PATH, LOG_DIR, __version__

logger = logging.getLogger("earditor.diagnostics")

REPO = "ssskay/earditor"
REPO_URL = f"https://github.com/{REPO}"
ISSUES_NEW_URL = f"{REPO_URL}/issues/new"


def release_url(version):
    """The GitHub release page for a version tag. Used by the what's-new toast."""
    tag = str(version or "").strip()
    if tag and tag[0] not in ("v", "V"):
        tag = f"v{tag}"
    return f"{REPO_URL}/releases/tag/{tag}" if tag else f"{REPO_URL}/releases/latest"


def _install_kind():
    """'packaged app' vs 'source checkout' — the single most useful bisector.

    py2app and PyInstaller both set sys.frozen; a source run never does. Half of
    the plausible bug reports here ("fpcalc not found", "where is my database")
    have different answers for the two, so lead with it.
    """
    return "packaged app" if getattr(sys, "frozen", False) else "source checkout"


def latest_log():
    """The newest log file, or None. One file is written per scan run."""
    try:
        logs = sorted(Path(LOG_DIR).glob("*.log"), key=lambda p: p.stat().st_mtime)
    except OSError as e:
        logger.debug("could not list %s (%s)", LOG_DIR, e)
        return None
    return logs[-1] if logs else None


def fields(include_paths=True):
    """The diagnostic facts, in report order. Never raises.

    include_paths=False drops anything containing a home directory — see the
    module docstring for why the prefilled bug report wants that.
    """
    out = {
        "Earditor": __version__,
        "Install": _install_kind(),
        # platform.platform() already carries OS name, release, and architecture
        # ('macOS-15.1-arm64-arm-64bit'), which is exactly the granularity that
        # separates "works for everyone" from "works except on Apple silicon".
        "OS": platform.platform(),
        "Python": platform.python_version(),
    }
    if include_paths:
        out["Database"] = str(DB_PATH)
        out["Logs"] = str(LOG_DIR)
        newest = latest_log()
        if newest:
            out["Latest log"] = str(newest)
    return out


def as_text(include_paths=True):
    """fields() as the plain 'Key: value' block that lands on the clipboard."""
    return "\n".join(f"{k}: {v}" for k, v in fields(include_paths).items())


def bug_report_url():
    """A 'Report a bug' link that arrives debuggable.

    GitHub prefills a new issue from ?body=, so the environment block is already
    there and the reporter only has to describe what happened.
    """
    body = (
        "### What happened\n\n\n"
        "### What I expected\n\n\n"
        "### Environment\n"
        f"{as_text(include_paths=False)}\n"
    )
    return f"{ISSUES_NEW_URL}?{urllib.parse.urlencode({'body': body})}"


def reveal_logs():
    """Open the logs directory in Finder/Explorer. Returns the path shown.

    The directory is created first: it doesn't exist until the first scan, and
    "nothing happened" is a worse answer than an empty folder. Raises OSError or
    subprocess errors, which the caller reports rather than swallows — this one
    is user-initiated, so a silent failure would just look broken.
    """
    directory = Path(LOG_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        cmd = ["open", str(directory)]
    elif sys.platform == "win32":
        cmd = ["explorer", str(directory)]
    else:
        cmd = ["xdg-open", str(directory)]
    # check=False on purpose: Windows' explorer.exe exits non-zero even when it
    # opened the window, so a returncode here means nothing.
    subprocess.run(cmd, check=False, timeout=10)
    logger.info("revealed logs directory: %s", directory)
    return str(directory)
