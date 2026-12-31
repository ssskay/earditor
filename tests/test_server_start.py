"""The review server must start without a DNS lookup: a slow one kept the app from opening."""
import http.server
import os
import sys
import unittest
from unittest import mock

from werkzeug.serving import make_server

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import review  # noqa: E402


class ServerStartTest(unittest.TestCase):
    def test_no_reverse_lookup(self):
        original = http.server.HTTPServer.server_bind
        self.addCleanup(setattr, http.server.HTTPServer, "server_bind", original)
        review.skip_reverse_dns()
        with mock.patch("socket.getfqdn", side_effect=AssertionError("DNS lookup")):
            server = make_server("127.0.0.1", 0, review.app)
        self.addCleanup(server.server_close)
        self.assertEqual(server.server_name, "127.0.0.1")
        self.assertGreater(server.server_port, 0)


if __name__ == "__main__":
    unittest.main()
