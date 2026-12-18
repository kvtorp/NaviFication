"""
The location hash (NaviPuter info/waypoints.md, decided 2026-12-08; the alphabet 2026-12-17, info/lights.md): a string
of 16 characters for a place, so that places near each other share a prefix. The one model of it: NaviMeris uses it
for the collections, and the device mirrors it (NaviPuter location_hash.cpp), tested on the values this model gives.

The cells come from the location vector, as S2 does, with no trigonometry and no singular point: the largest
component of the earth-fixed unit vector (x, y, z), with its sign, picks one of six faces of a cube; the other two,
divided by its size, give (u, v) on that face, each -1 to 1. A quadratic correction evens the cells' sizes to within
about 1.5 times across a face. Then each character halves the cell along both sides: one of four quarters.

    face    the largest component: 0 +x, 1 +y, 2 +z, 3 -x, 4 -y, 5 -z
    (u, v)  the two others in turn after it, x: (y, z), y: (z, x), z: (x, y), divided by its absolute value
    s, t    u and v corrected, 0 to 1: 0.5 * sqrt(1 + 3u) for u >= 0, 1 - 0.5 * sqrt(1 - 3u) below
    level k the k-th bit of s and of t from the top, of LEVELS bits each: the quarter 2 * bit(t) + bit(s)

The alphabet alternates digits and letters, so that the eye can count the places in a long hash: the face a digit 0
to 5, then a letter A to D, a digit 0 to 3, a letter, and so on. The cell edge is about 5,400 nm on the face, 10.5 nm
after 10 characters, 0.16 nm (300 m) after 16.

Computed in double precision, the same steps in the same order as on the device, so that the two agree but on a cell
edge, where a place is near both cells anyway.
"""

import math

LENGTH = 16
LEVELS = LENGTH - 1
FACE_CHARACTERS = "012345"
LETTERS = "ABCD"
DIGITS = "0123"


def face_of(x, y, z):
    """The face of the cube a unit vector points through, and its (u, v), each -1 to 1."""
    ax, ay, az = abs(x), abs(y), abs(z)

    if ax >= ay and ax >= az:
        return (0 if x >= 0 else 3), y / ax, z / ax

    if ay >= az:
        return (1 if y >= 0 else 4), z / ay, x / ay

    return (2 if z >= 0 else 5), x / az, y / az


def corrected(u):
    """u on the face, -1 to 1, made 0 to 1 with the quadratic correction that evens the cell sizes."""
    if u >= 0:
        return 0.5 * math.sqrt(1 + 3 * u)

    return 1 - 0.5 * math.sqrt(1 - 3 * u)


def cell_bits(value):
    """0 to 1 as LEVELS bits, the top one first; 1 itself the last cell."""
    cells = 1 << LEVELS
    return min(int(value * cells), cells - 1)


def location_hash(x, y, z):
    """The hash of the earth-fixed geocentric unit vector (x, y, z)."""
    face, u, v = face_of(x, y, z)
    s = cell_bits(corrected(u))
    t = cell_bits(corrected(v))
    characters = [FACE_CHARACTERS[face]]

    for level in range(LEVELS):
        bit = LEVELS - 1 - level
        quarter = 2 * ((t >> bit) & 1) + ((s >> bit) & 1)
        characters.append((LETTERS if level % 2 == 0 else DIGITS)[quarter])

    return "".join(characters)


def uncorrected(s):
    """corrected undone: s, 0 to 1, back to u, -1 to 1; beyond, it goes on past the face's edge."""
    if s >= 0.5:
        return (4 * s * s - 1) / 3

    return (1 - 4 * (1 - s) * (1 - s)) / 3


def vector_of(face, u, v):
    """The point (u, v) on a face, as a vector from the centre, not unit; face_of undone."""
    sign = 1 if face < 3 else -1

    return ((sign, u, v), (v, sign, u), (u, v, sign))[face % 3]


def quadrant_cells(x, y, z, length):
    """
    The cells of a hash of so many characters that a place is indexed in for the location index (the user, 2026-12-18,
    NaviPuter info/lights.md): its cell split into four quadrants, the cells the quadrant it is in touches. Its own,
    the one beside the quadrant on either side, and the one at its corner: four; two dead on a centre line, one dead
    in the centre. A cell's list then holds every place within half a side of it. A cell past a face's edge is found
    by its centre, carried on over the edge and put through the hash: so the cube's edges and corners are dealt with
    here once, and at a corner of the cube, where three cells meet, the fourth is one of the others.
    """
    face, u, v = face_of(x, y, z)
    cells = 1 << (length - 1)
    s = corrected(u) * cells
    t = corrected(v) * cells
    i = min(int(s), cells - 1)
    j = min(int(t), cells - 1)
    di = (s - i > 0.5) - (s - i < 0.5)
    dj = (t - j > 0.5) - (t - j < 0.5)
    found = []

    for ni, nj in ((i, j), (i + di, j), (i, j + dj), (i + di, j + dj)):
        cx, cy, cz = vector_of(face, uncorrected((ni + 0.5) / cells), uncorrected((nj + 0.5) / cells))
        size = math.sqrt(cx * cx + cy * cy + cz * cz)
        cell = location_hash(cx / size, cy / size, cz / size)[:length]

        if cell not in found:
            found.append(cell)

    return found


# The places the device's self test checks its hash against, as unit vectors: the faces' centres, the corners of the
# cube, the poles, the antimeridian, and places on the coasts
TEST_PLACES = (
    (1.0, 0.0, 0.0),
    (0.0, 1.0, 0.0),
    (0.0, 0.0, 1.0),
    (-1.0, 0.0, 0.0),
    (0.0, -1.0, 0.0),
    (0.0, 0.0, -1.0),
    (0.5773502691896258, 0.5773502691896258, 0.5773502691896258),
    (-0.5773502691896258, -0.5773502691896258, -0.5773502691896258),
    (-0.9999619230641713, 0.008726535498373935, 0.0),     # 0.5 degrees east of the antimeridian
    (-0.9999619230641713, -0.008726535498373935, 0.0),    # and west of it
    (0.7563114533542068, 0.1381234567890123, 0.6394812763451122),
    (0.7969253489912345, 0.2236547812341234, 0.5611234123412341),
    (-0.2615394727273431, -0.6514328574321243, 0.7122345612345612),
)


def test_values():
    """(x, y, z, hash) of TEST_PLACES, the vectors made unit."""
    values = []

    for x, y, z in TEST_PLACES:
        length = math.sqrt(x * x + y * y + z * z)
        values.append((x / length, y / length, z / length, location_hash(x / length, y / length, z / length)))

    return values
