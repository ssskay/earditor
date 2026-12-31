"""Accepting a match must change only what was accepted.

write_mp3 used to clear the whole ID3 tag before writing, losing album artist, genre,
year, track number, lyrics and comments. The Music.app step used to `add` the file
every time, which could list one file twice.
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

from mutagen.id3 import (APIC, COMM, GRP1, ID3, TALB, TCON, TDRC, TIT2, TPE1, TPE2,
                         TRCK, TSOP, USLT)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import itunes_bridge  # noqa: E402
import tagger  # noqa: E402

# Ten silent 128 kbps / 44.1 kHz MPEG-1 Layer III frames.
SILENT_MP3 = (b"\xff\xfb\x90\x64" + b"\x00" * 413) * 10


class TempMp3(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # Windows does not allow quotes in a file name.
        name = "a song.mp3" if os.name == "nt" else 'a "quoted" song.mp3'
        self.path = os.path.join(self.tmp.name, name)
        with open(self.path, "wb") as f:
            f.write(SILENT_MP3)
        id3 = ID3()
        for frame in (TIT2(encoding=3, text="Old title"), TPE1(encoding=3, text="Old artist"),
                      TPE2(encoding=3, text="Various Artists"), TALB(encoding=3, text="Old album"),
                      TCON(encoding=3, text="Vocaloid"), TDRC(encoding=3, text="2014"),
                      TRCK(encoding=3, text="7/12"), TSOP(encoding=3, text="artist, Old"),
                      USLT(encoding=3, lang="eng", desc="", text="la la"),
                      COMM(encoding=3, lang="eng", desc="", text="my note"),
                      APIC(encoding=3, mime="image/jpeg", type=3, desc="", data=b"ART")):
            id3.add(frame)
        id3.save(self.path)


class WriteMp3Test(TempMp3):
    def test_untouched_fields_survive(self):
        tagger.write_mp3(self.path, {"title": "New title", "artist": "New artist", "album": "New album"})
        id3 = ID3(self.path)
        self.assertEqual(str(id3["TIT2"]), "New title")
        self.assertEqual(str(id3["TPE1"]), "New artist")
        self.assertEqual(str(id3["TALB"]), "New album")
        self.assertEqual(str(id3["TPE2"]), "Various Artists")
        self.assertEqual(str(id3["TCON"]), "Vocaloid")
        self.assertEqual(str(id3["TDRC"]), "2014")
        self.assertEqual(str(id3["TRCK"]), "7/12")
        self.assertEqual(id3.getall("USLT")[0].text, "la la")
        self.assertEqual(str(id3.getall("COMM")[0]), "my note")
        self.assertEqual(id3.getall("APIC")[0].data, b"ART")

    def test_missing_field_is_not_blanked(self):
        tagger.write_mp3(self.path, {"title": "New title", "artist": "", "album": None})
        id3 = ID3(self.path)
        self.assertEqual(str(id3["TPE1"]), "Old artist")
        self.assertEqual(str(id3["TALB"]), "Old album")

    def test_stale_sort_name_goes_only_when_the_field_changes(self):
        tagger.write_mp3(self.path, {"title": "x", "artist": "Old artist"})
        self.assertIn("TSOP", ID3(self.path))
        tagger.write_mp3(self.path, {"title": "x", "artist": "New artist"})
        self.assertNotIn("TSOP", ID3(self.path))

    def test_album_artist_repeating_the_artist_follows_it(self):
        id3 = ID3(self.path)
        id3.setall("TPE2", [TPE2(encoding=3, text="Old artist")])
        id3.save(self.path)
        tagger.write_mp3(self.path, {"title": "x", "artist": "New artist"})
        self.assertEqual(str(ID3(self.path)["TPE2"]), "New artist")

    def test_grouping_replaces_both_grouping_frames(self):
        id3 = ID3(self.path)
        id3.add(GRP1(encoding=3, text="Opening"))
        id3.save(self.path)
        tagger.write_mp3(self.path, {"title": "x", "grouping": "Cover"})
        id3 = ID3(self.path)
        self.assertEqual(str(id3["TIT1"]), "Cover")
        self.assertNotIn("GRP1", id3)

    def test_failed_art_download_keeps_the_art(self):
        with mock.patch.object(tagger, "_download_art", return_value=(None, None)):
            tagger.write_mp3(self.path, {"title": "x", "art_url": "http://x/y.jpg"})
        self.assertEqual(ID3(self.path).getall("APIC")[0].data, b"ART")


class MusicStepTest(TempMp3):
    def apply(self, find):
        with mock.patch.object(tagger.config, "music_app_enabled", return_value=True), \
                mock.patch.object(tagger, "find_track_id", **find), \
                mock.patch.object(tagger, "refresh_and_add_to_playlist") as refresh:
            self.assertTrue(tagger.apply_tags(self.path, {"title": "New title"}))
        return refresh

    def test_song_already_in_library_is_passed_by_id(self):
        self.assertEqual(self.apply({"return_value": "ABC"}).call_args.kwargs["track_id"], "ABC")

    def test_new_song_has_no_id(self):
        self.assertIsNone(self.apply({"return_value": None}).call_args.kwargs["track_id"])

    def test_failed_lookup_adds_nothing_but_still_tags(self):
        self.apply({"side_effect": itunes_bridge.MusicLookupError("busy")}).assert_not_called()
        self.assertEqual(str(ID3(self.path)["TIT2"]), "New title")

    def script_for(self, track_id, path=None):
        done = mock.Mock(stdout="ok\n", stderr="", returncode=0)
        with mock.patch.object(itunes_bridge.subprocess, "run", return_value=done) as run:
            self.assertTrue(itunes_bridge.refresh_and_add_to_playlist(path or self.path, track_id=track_id))
        return run.call_args.args[0][-1]

    def test_known_song_is_never_added(self):
        script = self.script_for("ABC")
        self.assertNotIn("add (POSIX file", script)
        self.assertIn('whose persistent ID is "ABC"', script)

    def test_unknown_song_is_added(self):
        script = self.script_for(None, '/Music/a "quoted" song.mp3')
        self.assertIn('\\"quoted\\" song.mp3") to library playlist 1', script)


class LookupTest(TempMp3):
    def test_name_match_must_be_the_same_file(self):
        def fake(kind, *names, **kw):
            return [["WRONG", "/nope.mp3", "x"]] if kind == "names" else [["RIGHT", self.path]]
        with mock.patch.object(itunes_bridge, "_lookup", side_effect=fake):
            self.assertEqual(itunes_bridge.find_track_id(self.path, ("Old title",)), "RIGHT")

    def test_undo_lookup_does_not_guess(self):
        rows = [["A", "/a.mp3", "Ado"], ["B", "/b.mp3", "Ado"], ["C", "/c.mp3", "Kizuna AI"]]
        with mock.patch.object(itunes_bridge, "_lookup", return_value=rows):
            self.assertIsNone(itunes_bridge.find_track_location("Gira Gira", "Ado"))
            self.assertEqual(itunes_bridge.find_track_location("Gira Gira", "Kizuna AI"), "/c.mp3")


if __name__ == "__main__":
    unittest.main()
