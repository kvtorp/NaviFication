"""
The astronomy models against the measurements they were made from. Run from the repository root: python -m unittest
"""

import contextlib
import io
import unittest

from navification.models import alpha_centauri


class AlphaCentauri(unittest.TestCase):

    def test_against_measured_positions(self):
        report = io.StringIO()

        with contextlib.redirect_stdout(report):
            passed = alpha_centauri.check()

        self.assertTrue(passed, report.getvalue())


if __name__ == "__main__":
    unittest.main()
