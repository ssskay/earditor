#!/usr/bin/env python3
"""
app.py — native wrapper for the Earditor review UI (macOS and Windows).

Starts the existing Flask review server on a local port in a background thread and
shows it in a native window via pywebview — so Earditor runs as a double-click app
with no terminal. All of the review/verification logic is reused unchanged; this file
only adds the window shell. pywebview uses WebKit on macOS and WebView2 on Windows.

    python3 packaging/app.py                 # run the wrapped app in dev
    python3 packaging/setup_app.py py2app    # build Earditor.app  (see PACKAGING.md)
    pyinstaller packaging/setup_win.spec     # build Earditor.exe  (see PACKAGING.md)
"""

import logging
import os
import socket
import sys
import threading
import time
import webbrowser

# Make the project root importable + the working directory, whether launched from
# the repo, a py2app bundle ($RESOURCEPATH), or a PyInstaller one (sys._MEIPASS).
ROOT = (
    os.environ.get("RESOURCEPATH")
    or getattr(sys, "_MEIPASS", None)
    or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.chdir(ROOT)

import webview  # noqa: E402  (import after sys.path fix)

import config  # noqa: E402
import db  # noqa: E402
import diagnostics  # noqa: E402
import review  # noqa: E402
import update_check  # noqa: E402
from config import DB_PATH  # noqa: E402
from review import app, _free_port  # noqa: E402

log = logging.getLogger("earditor.app")


def _pick_folder():
    """Native folder chooser for the welcome card's "Change folder" control.

    Lives here because packaging/app.py owns the window: review.py must stay
    importable without a GUI toolkit for source installs and tests, so it gets
    this as an injected callback instead. Returns a path, or None if cancelled.
    """
    windows = webview.windows
    if not windows:
        return None
    result = windows[0].create_file_dialog(webview.FOLDER_DIALOG)
    if not result:
        return None
    # pywebview returns a tuple of selections even for a single-folder dialog.
    return result[0] if isinstance(result, (list, tuple)) else result


def _check_for_updates():
    """Menu "Check for updates" — run the button's own code path, not a copy.

    Calling update_check directly would leave the page showing stale state, so
    this drives the same JS the footer button does: one check, one banner, one
    toast, whichever way the user asked.
    """
    windows = webview.windows
    if not windows:
        return
    try:
        windows[0].evaluate_js("checkForUpdates()")
    except Exception as e:
        log.warning("Menu update check failed (%s) — falling back to a direct check", e)
        update_check.check_for_update(force=True)


def _build_menu():
    """The app menu, or [] on a pywebview that doesn't do menus.

    webview.menu arrived in pywebview 4.4 and the packaging pin is >=5, so this
    should always succeed — but the import is the honest capability probe, and a
    missing menu is a missing convenience, not a broken app.
    """
    try:
        from webview.menu import Menu, MenuAction, MenuSeparator
    except ImportError as e:
        log.info("pywebview has no menu support (%s) — skipping the app menu", e)
        return []
    return [
        Menu("Earditor", [
            MenuAction("Check for Updates…", _check_for_updates),
            MenuSeparator(),
            MenuAction("View on GitHub", lambda: webbrowser.open(diagnostics.REPO_URL)),
            MenuAction("Report a Bug…",
                       lambda: webbrowser.open(diagnostics.bug_report_url())),
        ]),
    ]


def _serve(port):
    # use_reloader=False is required: the reloader spawns a second process, which
    # breaks the pywebview main thread. debug stays off in the shipped app.
    review.skip_reverse_dns()
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)


def _wait_ready(port, timeout=10.0):
    """Block until the Flask server accepts connections (or timeout)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), 0.3):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def main():
    # A packaged app ships its own fpcalc, so AcoustID works with nothing installed.
    config.ensure_fpcalc()

    # --demo must work in the shipped app exactly as it does from source: it's the
    # support answer for "is it broken, or is it my setup?"
    demo = "--demo" in sys.argv[1:]
    title = "Earditor — Review"
    if demo:
        review.enable_demo()
        title = "Earditor — Review (demo)"
    else:
        db.init_db(str(DB_PATH))

    # Give the review UI a native folder picker. Demo mode never onboards, so it
    # has no use for one — and must not be able to repoint a real library.
    if not demo:
        review.FOLDER_PICKER = _pick_folder

    # Tell the page it's inside a native window: a target="_blank" link here has
    # nowhere to open, so the page routes external URLs through the system
    # browser via /api/open-external instead of navigating away from the app.
    review.NATIVE_SHELL = True
    # Belt and braces for anything the page's own interception misses — present
    # since pywebview 4.2, but the app must still start on a build without it.
    try:
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    except (AttributeError, TypeError) as e:
        log.debug("pywebview settings unavailable (%s)", e)

    # There is no App Store or Sparkle feed to tell a packaged user about a new
    # release, so ask GitHub once a day on a daemon thread. Startup never waits.
    update_check.start_background_check()
    review.record_startup()

    port = _free_port(int(os.environ.get("PORT", "5001")))
    threading.Thread(target=_serve, args=(port,), daemon=True).start()
    if not _wait_ready(port):
        raise RuntimeError("The local review service did not start in time")
    webview.create_window(
        title,
        f"http://127.0.0.1:{port}",
        width=1200, height=900, min_size=(760, 620),
    )
    menu = _build_menu()
    if menu:
        webview.start(menu=menu)
    else:
        webview.start()


if __name__ == "__main__":
    main()
