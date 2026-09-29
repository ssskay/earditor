"""Diagnostics, the logs reveal, and the external-link escape hatch.

The two things worth pinning down here are privacy and reach: the prefilled bug
report must not carry the user's home directory into a public GitHub issue, and
/api/open-external must not become "open any URL on this machine" just because
it exists. Neither is visible in normal use, which is exactly why they're tested.
"""

import os
import sys
import unittest
import urllib.parse
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import diagnostics  # noqa: E402
import review  # noqa: E402


class FieldsTests(unittest.TestCase):

    def test_the_basics_are_always_there(self):
        f = diagnostics.fields()
        self.assertEqual(f["Earditor"], diagnostics.__version__)
        for key in ("Install", "OS", "Python"):
            self.assertTrue(str(f.get(key)).strip(), f"{key} must not be blank")

    def test_paths_are_included_for_the_clipboard(self):
        f = diagnostics.fields(include_paths=True)
        self.assertIn("Database", f)
        self.assertIn("Logs", f)

    def test_paths_are_withheld_from_the_prefilled_issue(self):
        # A prefilled URL puts whatever it contains into a public issue by
        # default rather than by choice, and these paths carry a username.
        f = diagnostics.fields(include_paths=False)
        self.assertNotIn("Database", f)
        self.assertNotIn("Logs", f)
        self.assertNotIn("Latest log", f)

    def test_as_text_is_pasteable_key_values(self):
        lines = diagnostics.as_text().splitlines()
        self.assertTrue(all(": " in line for line in lines))
        self.assertTrue(lines[0].startswith("Earditor: "))

    def test_install_kind_distinguishes_a_packaged_app(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            self.assertEqual(diagnostics.fields()["Install"], "packaged app")
        self.assertEqual(diagnostics.fields()["Install"], "source checkout")


class BugReportUrlTests(unittest.TestCase):

    def _body(self):
        query = urllib.parse.urlsplit(diagnostics.bug_report_url()).query
        return urllib.parse.parse_qs(query)["body"][0]

    def test_it_points_at_a_new_issue_on_the_right_repo(self):
        self.assertTrue(
            diagnostics.bug_report_url().startswith(
                "https://github.com/ssskay/earditor/issues/new?"))

    def test_the_body_arrives_debuggable(self):
        body = self._body()
        self.assertIn(f"Earditor: {diagnostics.__version__}", body)
        self.assertIn("Python: ", body)
        self.assertIn("OS: ", body)

    def test_the_body_carries_no_filesystem_paths(self):
        body = self._body()
        self.assertNotIn(str(diagnostics.DB_PATH), body)
        self.assertNotIn(os.path.expanduser("~"), body)

    def test_release_url_tolerates_a_v_prefix_either_way(self):
        expected = "https://github.com/ssskay/earditor/releases/tag/v1.2.3"
        self.assertEqual(diagnostics.release_url("1.2.3"), expected)
        self.assertEqual(diagnostics.release_url("v1.2.3"), expected)
        self.assertTrue(diagnostics.release_url("").endswith("/releases/latest"))


class EndpointTests(unittest.TestCase):

    def setUp(self):
        review.app.config["TESTING"] = True
        self.client = review.app.test_client()

    def test_diagnostics_endpoint_serves_text_and_a_bug_url(self):
        body = self.client.get("/api/diagnostics").get_json()
        self.assertEqual(body["fields"]["Earditor"], diagnostics.__version__)
        self.assertIn("Earditor: ", body["text"])
        self.assertIn("/issues/new?", body["bug_report_url"])

    def test_reveal_logs_calls_the_platform_file_manager(self):
        with mock.patch("subprocess.run") as run:
            body = self.client.post("/api/reveal-logs").get_json()
        self.assertTrue(body["ok"])
        run.assert_called_once()
        self.assertEqual(len(run.call_args.args[0]), 2)     # [opener, directory]

    def test_reveal_logs_reports_failure_instead_of_looking_broken(self):
        with mock.patch("subprocess.run", side_effect=OSError("no opener")):
            response = self.client.post("/api/reveal-logs")
        self.assertEqual(response.status_code, 500)
        self.assertFalse(response.get_json()["ok"])

    def test_our_own_links_open(self):
        for url in (diagnostics.REPO_URL,
                    diagnostics.bug_report_url(),
                    "https://github.com/ssskay/earditor/releases/tag/v1.0.1",
                    "https://www.youtube.com/results?search_query=x"):
            with self.subTest(url=url[:60]):
                with mock.patch("webbrowser.open") as opener:
                    body = self.client.post("/api/open-external", json={"url": url}).get_json()
                self.assertTrue(body["ok"])
                opener.assert_called_once_with(url)

    def test_anything_else_is_refused_without_opening_a_browser(self):
        hostile = [
            "file:///etc/passwd",
            "javascript:alert(1)",
            "https://evil.example.com/",
            "https://github.com.evil.example.com/",
            "http://127.0.0.1:5001/api/accept",
            "",
            "   ",
            None,
        ]
        for url in hostile:
            with self.subTest(url=url):
                with mock.patch("webbrowser.open") as opener:
                    response = self.client.post("/api/open-external", json={"url": url})
                self.assertEqual(response.status_code, 400)
                opener.assert_not_called()

    def test_a_browser_that_wont_open_is_an_error_not_a_crash(self):
        with mock.patch("webbrowser.open", side_effect=RuntimeError("no browser")):
            response = self.client.post("/api/open-external",
                                        json={"url": diagnostics.REPO_URL})
        self.assertEqual(response.status_code, 500)


class PageTests(unittest.TestCase):
    """The footer links have to actually reach the template."""

    def setUp(self):
        review.app.config["TESTING"] = True
        self.client = review.app.test_client()

    def test_the_footer_carries_the_repo_and_bug_links(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('href="https://github.com/ssskay/earditor"', html)
        self.assertIn("/issues/new?body=", html)
        self.assertIn("copyDiagnostics()", html)
        self.assertIn("revealLogs(event)", html)

    def test_the_page_knows_whether_it_is_in_the_native_shell(self):
        self.assertIn("const NATIVE = false;", self.client.get("/").get_data(as_text=True))
        with mock.patch.object(review, "NATIVE_SHELL", True):
            self.assertIn("const NATIVE = true;",
                          self.client.get("/").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
