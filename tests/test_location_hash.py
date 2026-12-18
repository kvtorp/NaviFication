"""
The location hash model: its alphabet, and that near places share a prefix. Run from the repository root:
python -m unittest
"""

import math
import unittest

import random

from navification.location_hash import LENGTH, location_hash, quadrant_cells, test_values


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


def moved(point, distance, bearing):
    """The unit vector a distance (radians) from a unit vector, the bearing an angle about it."""
    x, y, z = point
    # Two directions across the point: any vector not along it, made square to it
    ax, ay, az = (0.0, 0.0, 1.0) if abs(z) < 0.9 else (1.0, 0.0, 0.0)
    ex, ey, ez = ay * z - az * y, az * x - ax * z, ax * y - ay * x
    size = math.sqrt(ex * ex + ey * ey + ez * ez)
    ex, ey, ez = ex / size, ey / size, ez / size
    nx, ny, nz = y * ez - z * ey, z * ex - x * ez, x * ey - y * ex
    dx = math.cos(bearing) * ex + math.sin(bearing) * nx
    dy = math.cos(bearing) * ey + math.sin(bearing) * ny
    dz = math.cos(bearing) * ez + math.sin(bearing) * nz
    c, s = math.cos(distance), math.sin(distance)
    return c * x + s * dx, c * y + s * dy, c * z + s * dz


class QuadrantCells(unittest.TestCase):

    def test_own_cell_first_and_at_most_four(self):
        rng = random.Random(1)

        for _ in range(2000):
            point = moved((1.0, 0.0, 0.0), math.acos(rng.uniform(-1, 1)), rng.uniform(0, 2 * math.pi))
            length = rng.randint(1, LENGTH)
            cells = quadrant_cells(*point, length)
            self.assertEqual(cells[0], location_hash(*point)[:length])
            self.assertTrue(1 <= len(cells) <= 4 and len(set(cells)) == len(cells))
            self.assertTrue(all(len(cell) == length for cell in cells))

    def test_centre_and_centre_line(self):
        self.assertEqual(quadrant_cells(1.0, 0.0, 0.0, 1), ["0"])
        self.assertEqual(len(quadrant_cells(*vector(0, 0), 1)), 1)
        self.assertEqual(len(quadrant_cells(*vector(20, 0), 1)), 2)

    def test_a_place_near_a_cell_is_in_its_list(self):
        """
        A place within a fifth of a cell's side of a position is in the list of the position's cell, at every length:
        anywhere, and near the cube's edges and corners, where the cells are smallest and the faces meet
        """
        rng = random.Random(2)
        corner = 1 / math.sqrt(3)
        centres = [None] * 3000 + [(1.0, rng.uniform(-1, 1), 1.0)] * 1000 + [(corner, corner, corner)] * 500

        for centre in centres:
            if centre is None:
                point = moved((1.0, 0.0, 0.0), math.acos(rng.uniform(-1, 1)), rng.uniform(0, 2 * math.pi))
            else:
                size = math.sqrt(sum(c * c for c in centre))
                point = moved(tuple(c / size for c in centre), rng.uniform(0, 0.02), rng.uniform(0, 2 * math.pi))

            length = rng.randint(1, LENGTH)
            side = (math.pi / 2) / (1 << (length - 1))
            place = moved(point, rng.uniform(0, 0.2 * side), rng.uniform(0, 2 * math.pi))
            self.assertIn(location_hash(*point)[:length], quadrant_cells(*place, length), (point, place, length))
