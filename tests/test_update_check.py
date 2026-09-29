"""Update check: semver precedence, cache expiry, and hostile API responses.

The whole module is best-effort — a user who is offline, rate-limited, or looking
at a repo with no releases must get "up to date" and no traceback. So every test
here asserts two things at once: the answer, and that nothing blew up.

Nothing in this file touches the network: urlopen is patched in every test that
could reach it, and the cache is redirected to a temp file so a run never reads
or writes the real DATA_DIR.
"""

import json
import os
import sys
import time
import unittest
import urllib.error
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import review  # noqa: E402
import update_check  # noqa: E402


class _FakeResponse:
    """The bare minimum of what urlopen() returns, as a context manager."""

    def __init__(self, body):
        self._body = body if isinstance(body, bytes) else body.encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _release(tag="v9.9.9", url="https://github.com/ssskay/earditor/releases/tag/v9.9.9"):
    return _FakeResponse(json.dumps({"tag_name": tag, "html_url": url}))


class SemverTests(unittest.TestCase):
    """parse_version / compare_versions — the cases string comparison gets wrong."""

    def test_numeric_ordering_beats_string_ordering(self):
        # "1.0.10" < "1.0.9" as strings; the whole point of parsing.
        self.assertEqual(update_check.compare_versions("1.0.1", "1.0.10"), -1)
        self.assertEqual(update_check.compare_versions("1.0.10", "1.0.1"), 1)
        self.assertEqual(update_check.compare_versions("1.9.0", "1.10.0"), -1)
        self.assertEqual(update_check.compare_versions("2.0.0", "10.0.0"), -1)

    def test_equality_and_leading_v(self):
        self.assertEqual(update_check.compare_versions("1.0.1", "1.0.1"), 0)
        self.assertEqual(update_check.compare_versions("v1.0.1", "1.0.1"), 0)
        self.assertEqual(update_check.compare_versions("V1.0.1", " 1.0.1 "), 0)

    def test_missing_components_read_as_zero(self):
        self.assertEqual(update_check.compare_versions("1.1", "1.1.0"), 0)
        self.assertEqual(update_check.compare_versions("2", "2.0.0"), 0)
        self.assertEqual(update_check.compare_versions("1.1", "1.1.1"), -1)

    def test_prerelease_sorts_below_its_release(self):
        self.assertEqual(update_check.compare_versions("1.1.0-rc.1", "1.1.0"), -1)
        self.assertEqual(update_check.compare_versions("1.1.0", "1.1.0-rc.1"), 1)
        # ...but still above the previous release.
        self.assertEqual(update_check.compare_versions("1.1.0-rc.1", "1.0.9"), 1)

    def test_prerelease_identifier_precedence(self):
        self.assertEqual(update_check.compare_versions("1.0.0-rc.2", "1.0.0-rc.10"), -1)
        self.assertEqual(update_check.compare_versions("1.0.0-alpha", "1.0.0-beta"), -1)
        # Numeric identifiers always rank below alphanumeric ones.
        self.assertEqual(update_check.compare_versions("1.0.0-1", "1.0.0-alpha"), -1)
        # More identifiers wins when the prefix is equal.
        self.assertEqual(update_check.compare_versions("1.0.0-rc", "1.0.0-rc.1"), -1)

    def test_build_metadata_is_ignored(self):
        self.assertEqual(update_check.compare_versions("1.0.1+abc", "1.0.1"), 0)
        self.assertEqual(update_check.compare_versions("1.0.1+abc", "1.0.1+xyz"), 0)

    def test_unparseable_versions_raise(self):
        for bad in ("", None, "latest", "v", "1.0.0-", "release-2026", "x1.2.3"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    update_check.parse_version(bad)

    def test_is_newer_never_raises(self):
        self.assertTrue(update_check.is_newer("2.0.0", "1.0.1"))
        self.assertFalse(update_check.is_newer("1.0.1", "1.0.1"))
        self.assertFalse(update_check.is_newer("1.0.0", "1.0.1"))
        # A garbage tag is "no update", not an exception.
        self.assertFalse(update_check.is_newer("nightly", "1.0.1"))


class CacheTestCase(unittest.TestCase):
    """Base: a throwaway cache file and a urlopen that fails the test if called."""

    def setUp(self):
        self._td = TemporaryDirectory()
        self.cache = Path(self._td.name) / "update_check.json"
        patches = [
            mock.patch.object(update_check, "CACHE_PATH", self.cache),
            mock.patch.dict(os.environ, {"EARDITOR_NO_UPDATE_CHECK": ""}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._td.cleanup)

    def write_cache(self, **fields):
        self.cache.write_text(json.dumps(fields), encoding="utf-8")

    def read_cache(self):
        return json.loads(self.cache.read_text(encoding="utf-8"))


class CacheExpiryTests(CacheTestCase):

    def test_fresh_cache_skips_the_network(self):
        self.write_cache(latest_version="9.9.9", checked_at=time.time(),
                         url="https://github.com/ssskay/earditor/releases/latest")
        with mock.patch("urllib.request.urlopen") as urlopen:
            status = update_check.check_for_update(current="1.0.1")
        urlopen.assert_not_called()
        self.assertTrue(status["update_available"])
        self.assertEqual(status["latest_version"], "9.9.9")

    def test_stale_cache_refetches(self):
        stale = time.time() - (update_check.CHECK_INTERVAL + 60)
        self.write_cache(latest_version="1.0.1", checked_at=stale)
        with mock.patch("urllib.request.urlopen", return_value=_release()) as urlopen:
            status = update_check.check_for_update(current="1.0.1")
        urlopen.assert_called_once()
        self.assertEqual(status["latest_version"], "9.9.9")
        self.assertTrue(status["update_available"])
        self.assertGreater(self.read_cache()["checked_at"], stale)

    def test_force_bypasses_a_fresh_cache(self):
        self.write_cache(latest_version="1.0.1", checked_at=time.time())
        with mock.patch("urllib.request.urlopen", return_value=_release()) as urlopen:
            status = update_check.check_for_update(force=True, current="1.0.1")
        urlopen.assert_called_once()
        self.assertEqual(status["latest_version"], "9.9.9")

    def test_missing_cache_checks_immediately(self):
        self.assertFalse(self.cache.exists())
        with mock.patch("urllib.request.urlopen", return_value=_release()) as urlopen:
            update_check.check_for_update(current="1.0.1")
        urlopen.assert_called_once()

    def test_request_identifies_itself(self):
        # GitHub rejects requests with no User-Agent, so this header is load-bearing.
        with mock.patch("urllib.request.urlopen", return_value=_release()) as urlopen:
            update_check.check_for_update(current="1.0.1")
        request = urlopen.call_args.args[0]
        self.assertIn("Earditor/", request.get_header("User-agent"))
        self.assertEqual(urlopen.call_args.kwargs["timeout"], update_check.TIMEOUT)

    def test_env_opt_out_never_asks(self):
        with mock.patch.dict(os.environ, {"EARDITOR_NO_UPDATE_CHECK": "1"}):
            with mock.patch("urllib.request.urlopen") as urlopen:
                status = update_check.check_for_update(force=True, current="1.0.1")
                self.assertIsNone(update_check.start_background_check())
        urlopen.assert_not_called()
        self.assertTrue(status["disabled"])
        self.assertFalse(status["update_available"])

    def test_cached_status_never_touches_the_network(self):
        self.write_cache(latest_version="2.0.0", checked_at=0)   # deliberately stale
        with mock.patch("urllib.request.urlopen") as urlopen:
            status = update_check.cached_status(current="1.0.1")
        urlopen.assert_not_called()
        self.assertTrue(status["update_available"])


class MalformedResponseTests(CacheTestCase):
    """Every failure mode must read as "up to date" and leave the cache alone."""

    def _expect_no_update(self, urlopen_kwargs):
        with mock.patch("urllib.request.urlopen", **urlopen_kwargs):
            status = update_check.check_for_update(force=True, current="1.0.1")
        self.assertFalse(status["update_available"])
        self.assertIsNone(status["latest_version"])
        self.assertFalse(self.cache.exists(), "a failed check must not write a cache")
        return status

    def test_not_json(self):
        self._expect_no_update({"return_value": _FakeResponse("<html>502</html>")})

    def test_json_but_not_an_object(self):
        self._expect_no_update({"return_value": _FakeResponse("[1, 2, 3]")})

    def test_object_without_a_tag(self):
        self._expect_no_update({"return_value": _FakeResponse('{"message": "Not Found"}')})

    def test_tag_of_the_wrong_type(self):
        self._expect_no_update({"return_value": _FakeResponse('{"tag_name": 42}')})

    def test_tag_that_is_not_a_version(self):
        self._expect_no_update({"return_value": _FakeResponse('{"tag_name": "nightly"}')})

    def test_http_error(self):
        err = urllib.error.HTTPError(update_check.API_URL, 403, "rate limited", {}, None)
        self._expect_no_update({"side_effect": err})

    def test_network_unreachable(self):
        self._expect_no_update({"side_effect": urllib.error.URLError("no route to host")})

    def test_timeout(self):
        self._expect_no_update({"side_effect": TimeoutError("timed out")})

    def test_hostile_html_url_falls_back_to_the_releases_page(self):
        body = json.dumps({"tag_name": "v9.9.9", "html_url": "javascript:alert(1)"})
        with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(body)):
            status = update_check.check_for_update(force=True, current="1.0.1")
        self.assertEqual(status["url"], update_check.RELEASES_URL)

    def test_corrupt_cache_file_is_ignored_not_fatal(self):
        self.cache.write_text("{not json at all", encoding="utf-8")
        with mock.patch("urllib.request.urlopen", return_value=_release()):
            status = update_check.check_for_update(current="1.0.1")
        self.assertEqual(status["latest_version"], "9.9.9")

    def test_non_numeric_checked_at_is_treated_as_never_checked(self):
        self.write_cache(latest_version="1.0.1", checked_at="yesterday")
        with mock.patch("urllib.request.urlopen", return_value=_release()) as urlopen:
            update_check.check_for_update(current="1.0.1")
        urlopen.assert_called_once()

    def test_older_release_is_not_an_update(self):
        with mock.patch("urllib.request.urlopen", return_value=_release(tag="v1.0.0")):
            status = update_check.check_for_update(force=True, current="1.0.1")
        self.assertFalse(status["update_available"])
        self.assertEqual(status["latest_version"], "1.0.0")


class DismissalTests(CacheTestCase):

    def test_dismissal_survives_a_later_check(self):
        with mock.patch("urllib.request.urlopen", return_value=_release(tag="v9.9.9")):
            update_check.check_for_update(force=True, current="1.0.1")
        status = update_check.dismiss("9.9.9")
        self.assertEqual(status["dismissed_version"], "9.9.9")

        # A refresh that finds the same version must not forget the dismissal...
        with mock.patch("urllib.request.urlopen", return_value=_release(tag="v9.9.9")):
            status = update_check.check_for_update(force=True, current="1.0.1")
        self.assertEqual(status["dismissed_version"], "9.9.9")
        self.assertTrue(status["update_available"])

        # ...and the NEXT release stops matching it, so the banner comes back.
        with mock.patch("urllib.request.urlopen", return_value=_release(tag="v10.0.0")):
            status = update_check.check_for_update(force=True, current="1.0.1")
        self.assertEqual(status["latest_version"], "10.0.0")
        self.assertEqual(status["dismissed_version"], "9.9.9")

    def test_dismissing_garbage_is_a_no_op(self):
        update_check.dismiss("not-a-version")
        self.assertIsNone(update_check.cached_status()["dismissed_version"])


class EndpointTests(CacheTestCase):
    """/api/update-status — GET is cached, POST is forced, dismiss persists."""

    def setUp(self):
        super().setUp()
        review.app.config["TESTING"] = True
        self.client = review.app.test_client()

    def test_get_serves_the_cache_without_asking_github(self):
        self.write_cache(latest_version="9.9.9", checked_at=time.time(),
                         url="https://github.com/ssskay/earditor/releases/tag/v9.9.9")
        with mock.patch("urllib.request.urlopen") as urlopen:
            body = self.client.get("/api/update-status").get_json()
        urlopen.assert_not_called()
        self.assertTrue(body["update_available"])
        self.assertEqual(body["latest_version"], "9.9.9")
        self.assertEqual(body["current_version"], update_check.__version__)

    def test_get_on_a_cold_cache_is_quiet_not_an_error(self):
        with mock.patch("urllib.request.urlopen") as urlopen:
            response = self.client.get("/api/update-status")
        urlopen.assert_not_called()
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.get_json()["update_available"])

    def test_post_forces_a_check(self):
        self.write_cache(latest_version="1.0.0", checked_at=time.time())
        with mock.patch("urllib.request.urlopen", return_value=_release()) as urlopen:
            body = self.client.post("/api/update-status").get_json()
        urlopen.assert_called_once()
        self.assertEqual(body["latest_version"], "9.9.9")

    def test_post_survives_github_being_down(self):
        with mock.patch("urllib.request.urlopen",
                        side_effect=urllib.error.URLError("down")):
            response = self.client.post("/api/update-status")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.get_json()["update_available"])

    def test_dismiss_endpoint_round_trip(self):
        response = self.client.post("/api/update-status/dismiss", json={"version": "9.9.9"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["ok"])
        self.assertEqual(self.client.get("/api/update-status").get_json()["dismissed_version"],
                         "9.9.9")

    def test_dismiss_requires_a_version(self):
        for payload in ({}, {"version": ""}, {"version": "   "}):
            with self.subTest(payload=payload):
                response = self.client.post("/api/update-status/dismiss", json=payload)
                self.assertEqual(response.status_code, 400)


class RunHistoryTests(CacheTestCase):
    """last_run_version — the state behind the "what's new" toast.

    The rule the toast depends on: announce an upgrade only when we can prove one
    happened. Everything else (a first run, a re-run of the same build, a
    downgrade, a corrupt flag) is silent.
    """

    def test_first_run_announces_nothing_but_records_the_version(self):
        notice = update_check.record_run(current="1.0.1")
        self.assertFalse(notice["upgraded"])
        self.assertTrue(notice["first_run"])
        self.assertIsNone(notice["previous_version"])
        self.assertEqual(self.read_cache()["last_run_version"], "1.0.1")

    def test_same_version_is_not_an_upgrade(self):
        update_check.record_run(current="1.0.1")
        notice = update_check.record_run(current="1.0.1")
        self.assertFalse(notice["upgraded"])
        self.assertFalse(notice["first_run"])
        self.assertEqual(notice["previous_version"], "1.0.1")

    def test_upgrade_announces_once_and_only_once(self):
        update_check.record_run(current="1.0.1")
        notice = update_check.record_run(current="1.1.0")
        self.assertTrue(notice["upgraded"])
        self.assertEqual(notice["previous_version"], "1.0.1")
        self.assertEqual(notice["version"], "1.1.0")
        self.assertEqual(self.read_cache()["last_run_version"], "1.1.0")
        # The next launch of the same build is just a launch.
        self.assertFalse(update_check.record_run(current="1.1.0")["upgraded"])

    def test_upgrade_uses_semver_not_string_order(self):
        update_check.record_run(current="1.0.9")
        self.assertTrue(update_check.record_run(current="1.0.10")["upgraded"])

    def test_downgrade_is_recorded_but_not_announced(self):
        update_check.record_run(current="1.1.0")
        notice = update_check.record_run(current="1.0.1")
        self.assertFalse(notice["upgraded"])
        self.assertFalse(notice["first_run"])
        # Recorded literally, so re-upgrading later announces 1.1.0 again — that
        # user really is seeing it arrive for a second time.
        self.assertEqual(self.read_cache()["last_run_version"], "1.0.1")
        self.assertTrue(update_check.record_run(current="1.1.0")["upgraded"])

    def test_prerelease_to_release_is_an_upgrade(self):
        update_check.record_run(current="1.1.0-rc.1")
        self.assertTrue(update_check.record_run(current="1.1.0")["upgraded"])

    def test_unparseable_last_run_version_reads_as_a_first_run(self):
        self.write_cache(last_run_version="nightly")
        notice = update_check.record_run(current="1.0.1")
        self.assertFalse(notice["upgraded"])
        self.assertTrue(notice["first_run"])
        self.assertEqual(self.read_cache()["last_run_version"], "1.0.1")

    def test_recording_a_run_leaves_the_update_cache_alone(self):
        self.write_cache(latest_version="9.9.9", dismissed_version="9.9.9",
                         checked_at=1234.0)
        update_check.record_run(current="1.0.1")
        cache = self.read_cache()
        self.assertEqual(cache["latest_version"], "9.9.9")
        self.assertEqual(cache["dismissed_version"], "9.9.9")
        self.assertEqual(cache["checked_at"], 1234.0)

    def test_a_version_check_leaves_the_run_history_alone(self):
        update_check.record_run(current="1.0.1")
        with mock.patch("urllib.request.urlopen", return_value=_release()):
            update_check.check_for_update(force=True, current="1.0.1")
        self.assertEqual(self.read_cache()["last_run_version"], "1.0.1")


class OneTimeNudgeTests(CacheTestCase):
    """mark_seen — "exactly once, ever", including across an app upgrade."""

    def test_first_claim_wins_and_every_later_one_loses(self):
        self.assertFalse(update_check.was_seen("star"))
        self.assertTrue(update_check.mark_seen("star"))
        self.assertFalse(update_check.mark_seen("star"))
        self.assertFalse(update_check.mark_seen("star"))
        self.assertTrue(update_check.was_seen("star"))

    def test_nudges_are_independent(self):
        update_check.mark_seen("star")
        self.assertFalse(update_check.was_seen("something-else"))
        self.assertTrue(update_check.mark_seen("something-else"))

    def test_the_flag_survives_an_upgrade_and_a_version_check(self):
        update_check.mark_seen("star")
        update_check.record_run(current="1.0.1")
        update_check.record_run(current="2.0.0")
        with mock.patch("urllib.request.urlopen", return_value=_release()):
            update_check.check_for_update(force=True, current="2.0.0")
        update_check.dismiss("9.9.9")
        self.assertFalse(update_check.mark_seen("star"),
                         "an upgrade must not hand out the one-time nudge again")

    def test_a_corrupt_seen_block_does_not_lose_the_claim(self):
        self.write_cache(seen="not a dict")
        self.assertFalse(update_check.was_seen("star"))
        self.assertTrue(update_check.mark_seen("star"))
        self.assertFalse(update_check.mark_seen("star"))


class StartupNoticeEndpointTests(CacheTestCase):
    """/api/startup-notice and /api/nudge/<key> — the show-once wiring."""

    def setUp(self):
        super().setUp()
        review.app.config["TESTING"] = True
        self.client = review.app.test_client()
        self.addCleanup(setattr, review, "STARTUP_NOTICE", None)
        self.addCleanup(setattr, review, "DEMO", review.DEMO)
        review.STARTUP_NOTICE = None

    def test_no_upgrade_means_a_quiet_page(self):
        review.record_startup()                      # first run: nothing to say
        body = self.client.get("/api/startup-notice").get_json()
        self.assertFalse(body["upgraded"])

    def test_an_upgrade_is_served_once_then_forgotten(self):
        self.write_cache(last_run_version="0.9.0")
        review.record_startup()
        body = self.client.get("/api/startup-notice").get_json()
        self.assertTrue(body["upgraded"])
        self.assertEqual(body["version"], update_check.__version__)
        self.assertEqual(
            body["url"],
            f"https://github.com/ssskay/earditor/releases/tag/v{update_check.__version__}")
        # A reload must not re-announce it.
        self.assertFalse(self.client.get("/api/startup-notice").get_json()["upgraded"])

    def test_demo_mode_records_nothing(self):
        review.DEMO = True
        self.assertIsNone(review.record_startup())
        self.assertFalse(self.cache.exists())

    def test_star_nudge_endpoint_shows_once(self):
        self.assertTrue(self.client.post("/api/nudge/star").get_json()["show"])
        self.assertFalse(self.client.post("/api/nudge/star").get_json()["show"])

    def test_demo_mode_never_spends_the_star_nudge(self):
        review.DEMO = True
        self.assertFalse(self.client.post("/api/nudge/star").get_json()["show"])
        review.DEMO = False
        self.assertTrue(self.client.post("/api/nudge/star").get_json()["show"])

    def test_unknown_nudge_is_a_404_not_a_new_flag(self):
        self.assertEqual(self.client.post("/api/nudge/whatever").status_code, 404)


if __name__ == "__main__":
    unittest.main()
