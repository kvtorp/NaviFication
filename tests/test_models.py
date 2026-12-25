"""
The astronomy models against the measurements they were made from. Run from the repository root: python -m unittest
"""

import contextlib
import io
import unittest

from navification.fetch import cache_folder
from navification.load import load
from navification.models import alpha_centauri, wmm


class AlphaCentauri(unittest.TestCase):

    def test_against_measured_positions(self):
        report = io.StringIO()

        with contextlib.redirect_stdout(report):
            passed = alpha_centauri.check()

        self.assertTrue(passed, report.getvalue())


class WorldMagneticModel(unittest.TestCase):

    def test_legendre_known_values(self):
        # Schmidt semi-normalised: P(1,0) = sin, P(1,1) = cos, P(2,0) = (3 sin^2 - 1) / 2, P(2,2) = sqrt(3) cos^2 / 2
        x = 0.6
        p, dp = wmm.legendre(2, x)
        self.assertAlmostEqual(p[1][0], x)
        self.assertAlmostEqual(p[1][1], 0.8)
        self.assertAlmostEqual(p[2][0], (3 * x * x - 1) / 2)
        self.assertAlmostEqual(p[2][2], 3 ** 0.5 * 0.64 / 2)
        # d sin / d latitude = cos
        self.assertAlmostEqual(dp[1][0], 0.8)

    def test_order(self):
        self.assertEqual([wmm.order(n, m) for n, m in ((1, 0), (1, 1), (2, 0), (12, 12))], [0, 1, 2, 89])

    def test_against_noaa_test_values(self):
        definitions = load()
        magnetic = definitions.magnetic
        archive = f"{cache_folder()}/{definitions.sources[magnetic.source].file}"

        try:
            model = wmm.parse_cof(wmm.read_archive(archive, magnetic.coefficients))
            values = wmm.parse_test_values(wmm.read_archive(archive, magnetic.test_values))
        except OSError:
            self.skipTest("the model's archive is not in the source cache: python -m navification.fetch")

        field_error, declination_error = wmm.largest_error(model, magnetic.reference_radius, values)
        self.assertEqual(len(values), 100)
        self.assertLessEqual(field_error, magnetic.test_field)
        self.assertLessEqual(declination_error, 0.0051)


if __name__ == "__main__":
    unittest.main()
