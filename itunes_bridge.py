#!/usr/bin/env python3
"""
itunes_bridge.py — AppleScript integration with Music.app (from Shazamer V3).

On accept, refresh the track so new ID3 tags show immediately, and add it to the
Earditor playlist (created on first use).
"""

import json
import logging
import os
import subprocess

logger = logging.getLogger("earditor.itunes_bridge")

DEFAULT_PLAYLIST = "Earditor — Tagged"
# Name used before Earditor. Rename it in place so its tracks remain intact.
LEGACY_PLAYLIST = "Shazamer — Tagged"


class MusicLookupError(RuntimeError):
    """Music.app could not be read. Not the same as "the song is not there"."""


# Music.app rejects `whose location is ...`, so match by name first (fast) and fall
# back to reading every location (a few seconds on a 12,000-song library).
_LOOKUP_JS = """
function run(argv) {
  var lib = Application("Music").libraryPlaylists[0], out = [];
  if (argv[0] === "all") {
    var p = lib.fileTracks.persistentID(), l = lib.fileTracks.location();
    if (p.length !== l.length) throw new Error("library changed while reading");
    for (var i = 0; i < p.length; i++) if (l[i]) out.push([p[i], String(l[i])]);
  } else {
    argv.slice(1).forEach(function (n) {
      lib.fileTracks.whose({name: n})().forEach(function (t) {
        var loc = t.location();
        if (loc) out.push([t.persistentID(), String(loc), t.artist()]);
      });
    });
  }
  return JSON.stringify(out);
}
"""


def _lookup(*args, timeout=60):
    try:
        r = subprocess.run(
            ["osascript", "-l", "JavaScript", "-e", _LOOKUP_JS, *args],
            capture_output=True, text=True, timeout=timeout,
        )
        if r.returncode != 0:
            raise MusicLookupError((r.stderr or "").strip()[:300])
        return json.loads(r.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        raise MusicLookupError(str(e)[:300]) from e


def _same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def find_track_id(filepath, names=()):
    """
    Persistent ID of the library entry that plays `filepath`, or None if the library
    has no such entry. `names` are likely titles, tried first because it is quicker.
    Raises MusicLookupError when Music.app cannot be read.
    """
    names = [n for n in dict.fromkeys(names) if n]
    if names:
        for row in _lookup("names", *names):
            if _same_file(row[1], filepath):
                return row[0]
    for pid, path in _lookup("all"):
        if _same_file(path, filepath):
            return pid
    return None


def find_track_location(title, artist):
    """
    Current POSIX path of the library track with this name + artist, or None.
    Music.app relocates files after tagging, so an accepted track's stored path can
    go stale — undo uses this to find where the file actually lives now. When two
    different files share the name + artist, returns None rather than guessing.
    """
    if not title:
        return None
    try:
        rows = _lookup("names", title)
    except MusicLookupError as e:
        logger.warning("find_track_location failed: %s", e)
        return None
    paths = {r[1] for r in rows if not artist or (r[2] or "").lower() == artist.lower()}
    if len(paths) > 1:
        logger.warning("%d library files are named %r; not guessing which one moved",
                       len(paths), title)
    return paths.pop() if len(paths) == 1 else None


def _q(s):
    """Escape a string for an AppleScript double-quoted literal."""
    return s.replace("\\", "\\\\").replace('"', '\\"')


def refresh_and_add_to_playlist(filepath, playlist_name=DEFAULT_PLAYLIST, art_file=None,
                                track_id=None):
    """
    Refresh the track's tags in Music.app and add it to `playlist_name`
    (creating the playlist if needed). Returns True on success.

    `track_id` is the library entry already playing this file (see find_track_id).
    Only when it is None is the file added: adding a file Music.app already has can
    leave it listed twice.

    If `art_file` (a path to an image) is given, the track's artwork is set
    explicitly from it — a plain `refresh` does NOT re-read cached artwork, so this
    is what actually makes Music.app show the new cover.
    """
    fp, pl, legacy = _q(filepath), _q(playlist_name), _q(LEGACY_PLAYLIST)
    if track_id:
        get_track = ('set the_track to (first track of library playlist 1 '
                     f'whose persistent ID is "{_q(track_id)}")')
    else:
        get_track = f'set the_track to add (POSIX file "{fp}") to library playlist 1'
    art_block = ""
    if art_file:
        af = _q(art_file)
        art_block = f'''
            try
                set data of artwork 1 of the_track to (read (POSIX file "{af}") as picture)
            end try'''
    script = f'''
    tell application "Music"
        try
            if not (exists playlist "{pl}") then
                if (exists playlist "{legacy}") then
                    -- rename the legacy playlist; preserve its tracks
                    set name of playlist "{legacy}" to "{pl}"
                else
                    make new playlist with properties {{name:"{pl}"}}
                end if
            end if
            {get_track}
            delay 0.5
            refresh the_track{art_block}
            delay 0.3
            set the_id to persistent ID of the_track
            if not (exists (first track of playlist "{pl}" whose persistent ID is the_id)) then
                duplicate the_track to playlist "{pl}"
            end if
            return "ok"
        on error err_msg
            return "error: " & err_msg
        end try
    end tell
    '''
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=30,
        )
        output = result.stdout.strip()
        if output == "ok":
            logger.info("  ✅ Music.app refreshed + added to playlist “%s”", playlist_name)
            return True
        logger.warning("  ⚠ iTunes bridge: %s", output or result.stderr.strip())
        return False
    except Exception as e:
        logger.error("  iTunes bridge failed: %s", e)
        return False
