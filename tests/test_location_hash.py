"""
The location hash model: its alphabet, and that near places share a prefix. Run from the repository root:
python -m unittest
"""

import math
import unittest

from navification.location_hash import LENGTH, location_hash, test_values


def vector(latitude, longitude):
    """The unit vector of a geocentric latitude and longitude, degrees."""
    phi, lam = math.radians(latitude), math.radians(longitude)
    return math.cos(phi) * math.cos(lam), math.cos(phi) * math.sin(lam), math.sin(phi)


def shared(a, b):
    n = 0

    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1

    return n


class LocationHash(unittest.TestCase):

    def test_alphabet_alternates(self):
        for *_, value in test_values():
            self.assertEqual(len(value), LENGTH)
            self.assertIn(value[0], "012345")

            for n, character in enumerate(value[1:], start=1):
                self.assertIn(character, "ABCD" if n % 2 else "0123", value)

    def test_faces(self):
        self.assertEqual([location_hash(*v)[0] for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1), (-1, 0, 0), (0, -1, 0),
                                                         (0, 0, -1))], list("012345"))

    def test_near_places_share_a_prefix(self):
        # Formentor and a place 200 m from it, inside one 300 m cell or in the next: a long prefix either way, often
        a = location_hash(*vector(39.9620, 3.2130))
        b = location_hash(*vector(39.9620, 3.2150))
        far = location_hash(*vector(35.8, 14.5))
        self.assertGreaterEqual(shared(a, b), 10)
        self.assertLess(shared(a, far), shared(a, b))

    def test_a_shared_prefix_bounds_the_distance(self):
        # Places sharing 11 characters lie in one cell of about 10 nm or less: never more than 30 nm apart
        places = [(lat / 4, lon / 4) for lat in range(140, 180) for lon in range(-40, 40, 3)]
        hashes = [(location_hash(*vector(*p)), p) for p in places]

        for h, p in hashes:
            for g, q in hashes:
                if h[:11] == g[:11]:
                    a, b = vector(*p), vector(*q)
                    angle = math.degrees(math.acos(min(1.0, sum(x * y for x, y in zip(a, b)))))
                    self.assertLess(angle * 60, 30)


if __name__ == "__main__":
    unittest.main()
