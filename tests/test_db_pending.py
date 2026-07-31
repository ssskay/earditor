"""Unit tests for db.add_pending durability.

add_pending used to INSERT without committing, so a caller that added a pending
row and did nothing else lost it on close. Its only production caller happened
to follow up with a committing write on the same connection, which masked the
bug. These tests pin the commit down directly.
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402


class AddPendingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test.db")
        self.addCleanup(self.tmp.cleanup)

    def test_pending_row_survives_connection_close(self):
        conn = db.init_db(self.db_path)
        db.add_pending(conn, "/music/a.mp3")
        conn.close()

        conn2 = db.connect(self.db_path)
        self.addCleanup(conn2.close)
        self.assertEqual(list(db.iter_pending(conn2)), ["/music/a.mp3"])

    def test_returns_true_only_for_a_newly_added_row(self):
        conn = db.init_db(self.db_path)
        self.addCleanup(conn.close)
        self.assertTrue(db.add_pending(conn, "/music/a.mp3"))
        self.assertFalse(db.add_pending(conn, "/music/a.mp3"))


if __name__ == "__main__":
    unittest.main()
