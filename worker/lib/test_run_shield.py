"""run_shield's pure parts. The model itself is gated and multi-gigabyte, so it is not loaded here."""

import os
import tempfile
import unittest

import run_shield as rs


class ListTests(unittest.TestCase):
    def test_reads_frame_half_path_and_skips_malformed_lines(self):
        p = os.path.join(tempfile.mkdtemp(), "l.txt")
        with open(p, "w") as f:
            f.write("12\tL\t/a/12_L.jpg\n12\tR\t/a/12_R.jpg\nbad line\n24\t\t/a/24.jpg\n")
        self.assertEqual(rs.read_list(p), [(12, "L", "/a/12_L.jpg"), (12, "R", "/a/12_R.jpg"),
                                           (24, "", "/a/24.jpg")])


class PolicyTests(unittest.TestCase):
    def test_our_rubric_is_asked_directly(self):
        """The built-in 'sexual' policy is about explicit acts; the filter's question is any exposed
        breast, buttock or genitals, however small — so it has its own policy, and so does gore."""
        self.assertIn("nudity", rs.CUSTOM_POLICIES)
        self.assertIn("areola", rs.CUSTOM_POLICIES["nudity"])
        self.assertIn("gore", rs.CUSTOM_POLICIES)
        self.assertEqual(rs.DEFAULT_POLICIES[0], "nudity")


if __name__ == "__main__":
    unittest.main()
