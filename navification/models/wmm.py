"""
The World Magnetic Model: the Earth's main field at a place and date from the Gauss coefficients of a WMM.COF file,
by the equations of the WMM technical report (NOAA NCEI and the British Geological Survey, "The US/UK World Magnetic
Model for 2025-2030"). The model of decisions/magnetic.toml. Used by NaviMeris, which makes magnetic.bin and checks it,
and by NaviPuter, whose firmware runs the same equations, so that the two agree. Standard library only. Run on its own,
it checks itself against NOAA's test values:

    python -m navification.models.wmm

The steps, as the report gives them:
- the geodetic latitude, longitude and height on WGS 84 turned into geocentric spherical coordinates;
- the coefficients at the date, g + g_dot (t - epoch), h the same;
- the field in spherical coordinates, X' north, Y' east, Z' down, as sums over the Schmidt semi-normalised associated
  Legendre functions of the sine of the geocentric latitude, without the Condon-Shortley phase;
- X' and Z' turned back through the difference of the two latitudes, to the geodetic north and down.
The declination, the variation of the navigator, is atan2(Y, X), east positive; the horizontal field H is the length
of (X, Y).
"""

import math
import os
import sys
import zipfile
from dataclasses import dataclass

# WGS 84, km
WGS84_A = 6378.137
WGS84_F = 1 / 298.257223563
WGS84_E2 = WGS84_F * (2 - WGS84_F)


@dataclass(frozen=True)
class Coefficient:
    n: int
    m: int
    g: float            # nT
    h: float
    g_dot: float        # nT/yr
    h_dot: float


@dataclass(frozen=True)
class Model:
    name: str           # "WMM-2025"
    epoch: float        # decimal year
    released: str       # the date on the file's first line, as written
    coefficients: tuple  # of Coefficient, n the slower, then m

    @property
    def degree(self):
        return max(c.n for c in self.coefficients)


def order(n, m):
    """The record's place: n the slower, 1 <= n, 0 <= m <= n."""
    return n * (n + 1) // 2 + m - 1


def parse_cof(text):
    """A WMM.COF file: its first line the epoch, the name and the release date; then n m g h g_dot h_dot a line, up
    to a line of nines."""
    lines = [line for line in text.splitlines() if line.strip()]
    first = lines[0].split()
    coefficients = []

    for line in lines[1:]:
        if line.strip().startswith("9999"):
            break

        n, m, g, h, g_dot, h_dot = line.split()
        coefficients.append(Coefficient(int(n), int(m), float(g), float(h), float(g_dot), float(h_dot)))

    expected = [(n, m) for n in range(1, coefficients[-1].n + 1) for m in range(n + 1)]

    if [(c.n, c.m) for c in coefficients] != expected:
        raise ValueError("the coefficients do not run n = 1, 2 ... with m = 0 ... n each")

    return Model(first[1], float(first[0]), first[2] if len(first) > 2 else "", tuple(coefficients))


def read_archive(path, member):
    with zipfile.ZipFile(path) as archive:
        return archive.read(member).decode("ascii")


def legendre(degree, x):
    """The Schmidt semi-normalised associated Legendre functions P[n][m] of x = sin(latitude), and their derivatives
    by the latitude dP[n][m]. The derivative divides by cos(latitude): not at a pole."""
    c = math.sqrt(max(0.0, 1 - x * x))
    p = [[0.0] * (degree + 1) for _ in range(degree + 1)]
    dp = [[0.0] * (degree + 1) for _ in range(degree + 1)]
    p[0][0] = 1.0

    for n in range(1, degree + 1):
        p[n][n] = c if n == 1 else math.sqrt((2 * n - 1) / (2 * n)) * c * p[n - 1][n - 1]

        for m in range(n):
            below = p[n - 2][m] if n >= 2 else 0.0
            p[n][m] = ((2 * n - 1) * x * p[n - 1][m] - math.sqrt((n - 1) ** 2 - m * m) * below) / math.sqrt(n * n - m * m)

    for n in range(1, degree + 1):
        for m in range(n + 1):
            before = p[n - 1][m] if m <= n - 1 else 0.0
            dp[n][m] = (math.sqrt(n * n - m * m) * before - n * x * p[n][m]) / c

    return p, dp


def field(model, reference_radius, latitude, longitude, height, year):
    """The field X north, Y east, Z down, nT, at a geodetic latitude and longitude (degrees), a height above the
    ellipsoid (km), and a decimal year."""
    phi = math.radians(latitude)
    lam = math.radians(longitude)
    rc = WGS84_A / math.sqrt(1 - WGS84_E2 * math.sin(phi) ** 2)
    p_axis = (rc + height) * math.cos(phi)
    z_axis = (rc * (1 - WGS84_E2) + height) * math.sin(phi)
    r = math.hypot(p_axis, z_axis)
    phi_c = math.asin(z_axis / r)
    dt = year - model.epoch
    p, dp = legendre(model.degree, math.sin(phi_c))
    x_s = y_s = z_s = 0.0

    for c in model.coefficients:
        g = c.g + dt * c.g_dot
        h = c.h + dt * c.h_dot
        ratio = (reference_radius / r) ** (c.n + 2)
        cos_ml = math.cos(c.m * lam)
        sin_ml = math.sin(c.m * lam)
        x_s -= ratio * (g * cos_ml + h * sin_ml) * dp[c.n][c.m]
        y_s += ratio * c.m * (g * sin_ml - h * cos_ml) * p[c.n][c.m]
        z_s -= ratio * (c.n + 1) * (g * cos_ml + h * sin_ml) * p[c.n][c.m]

    y_s /= math.cos(phi_c)
    turn = phi_c - phi
    x = x_s * math.cos(turn) - z_s * math.sin(turn)
    z = x_s * math.sin(turn) + z_s * math.cos(turn)
    return x, y_s, z


def declination(x, y):
    """Degrees, east positive: the variation."""
    return math.degrees(math.atan2(y, x))


@dataclass(frozen=True)
class TestValue:
    year: float
    height: float       # km
    latitude: float     # degrees
    longitude: float
    declination: float  # degrees, to 0.01
    x: float            # nT
    y: float
    z: float


def parse_test_values(text):
    """NOAA's WMM20xx_TestValues.txt: year, height, latitude, longitude, D, I, H, X, Y, Z, ... a line."""
    values = []

    for line in text.splitlines():
        parts = line.split()

        if not parts or line.lstrip().startswith("#"):
            continue

        year, height, latitude, longitude, d, _, _, x, y, z = (float(v) for v in parts[:10])
        values.append(TestValue(year, height, latitude, longitude, d, x, y, z))

    return values


def largest_error(model, reference_radius, values):
    """nT: the largest difference of X, Y or Z from the test values, and degrees: of the declination."""
    field_error = 0.0
    declination_error = 0.0

    for value in values:
        x, y, z = field(model, reference_radius, value.latitude, value.longitude, value.height, value.year)
        field_error = max(field_error, abs(x - value.x), abs(y - value.y), abs(z - value.z))
        declination_error = max(declination_error, abs(declination(x, y) - value.declination))

    return field_error, declination_error


def main():
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from navification.fetch import source_path
    from navification.load import load

    definitions = load()
    magnetic = definitions.magnetic
    archive = source_path(magnetic.source, definitions)
    model = parse_cof(read_archive(archive, magnetic.coefficients))
    values = parse_test_values(read_archive(archive, magnetic.test_values))
    field_error, declination_error = largest_error(model, magnetic.reference_radius, values)
    sound = field_error <= magnetic.test_field

    print(f"{model.name}, epoch {model.epoch}, degree {model.degree}, {len(model.coefficients)} coefficients: "
          f"{len(values)} test values, the field within {field_error:.2e} nT (allowed {magnetic.test_field}), the "
          f"declination within {declination_error:.4f} degrees of the printed values: {'OK' if sound else 'FAILED'}")
    return 0 if sound else 1


if __name__ == "__main__":
    sys.exit(main())
