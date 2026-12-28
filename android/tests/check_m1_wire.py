"""Offline checks for the M1 Android exit-evidence reader."""
import unittest

from scripts.m1_wire import permission_exit

TARGET = "app.link.mobile.m1verify"
FIRST = """ApplicationExitInfo #0:
  timestamp=example pid=19220 realUid=10148
  process=app.link.mobile.m1verify reason=8 (PERMISSION CHANGE) subreason=0 (UNKNOWN)
"""
SECOND = """ApplicationExitInfo #1:
  timestamp=example pid=1922 realUid=10148
  process=app.link.mobile.m1verify reason=10 (USER REQUESTED)
"""


class ExitEvidence(unittest.TestCase):
    def test_multiline(self):
        permission_exit(FIRST+SECOND, "19220", TARGET)

    def test_rejects_prefix_match_and_adjacent_reason(self):
        with self.assertRaises(AssertionError):
            permission_exit(FIRST+SECOND, "1922", TARGET)

    def test_reused_pid_requires_latest_record(self):
        with self.assertRaises(AssertionError):
            permission_exit(SECOND+FIRST.replace("19220", "1922"), "1922", TARGET)

    def test_rejects_wrong_process(self):
        with self.assertRaises(AssertionError):
            permission_exit(FIRST, "19220", TARGET+".other")


if __name__ == "__main__":
    unittest.main()
