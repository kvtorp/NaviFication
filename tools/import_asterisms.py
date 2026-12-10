"""
Imports the asterisms, the lines that join stars into the shapes the eye finds in the sky, from the navigator's
celestial globe, an OpenSCAD model (StarSphere's constellations.scad), into decisions/asterisms.toml. Run by hand, from
the repository root, when the model changes; the model is only read. The TOML may be edited by hand after: an import
replaces it whole.

    python tools/import_asterisms.py PATH/TO/constellations.scad

The model holds ConstellationPoints: for each asterism its name, its stars as [name, [right ascension, declination]]
in degrees, J2000, written with two functions of its own, and its lines as pairs of indices into its stars. The
functions are taken as the model means them:
    hatoDec(h, m, s)                 15 (h + m/60 + s/3600), negative h negative; h = 0 positive
    base60toDec(d, m, s[, zerosign]) d + m/60 + s/3600 with the sign of d; d = 0 takes the sign of zerosign (1 if
                                     not given). OpenSCAD's sign(0) is 0, so the model itself makes a declination
                                     of zero degrees 0 whatever its minutes; that is not what it means, and not taken
Comments, // and /* */, are left out, and with them the asterisms commented out. The lines are written by the names of
the stars they join, which must be unique within an asterism; the loader checks the result (navification.load).
"""

import json
import os
import re
import sys

OUTPUT = os.path.join("decisions", "asterisms.toml")

HEADER = """\
# The asterisms: the lines that join stars into the shapes the eye finds in the sky, drawn behind the bodies on the
# device's planisphere, so that the bodies can be found by them. A background, not a navigation source: the stars are
# not navigation stars, though many are, and their directions are as the navigator's celestial globe has them.
#
# Imported from the globe's OpenSCAD model, constellations.scad, by tools/import_asterisms.py; edited by hand after,
# if need be, until the next import replaces the whole.
#
# name: the asterism's, as written. stars: each star's name, unique within its asterism, and its direction, J2000:
#   ra right ascension and dec declination, degrees. lines: pairs of the stars' names, each joined by a line.
"""

NUMBER = r"\s*(-?\d+(?:\.\d*)?)\s*"
HOURS = re.compile(r"hatoDec\(" + NUMBER + "," + NUMBER + "," + NUMBER + r"\)")
DEGREES = re.compile(r"base60toDec\(" + NUMBER + "," + NUMBER + "," + NUMBER + r"(?:," + NUMBER + r")?\)")


def hours_to_degrees(match):
    hours, minutes, seconds = (float(g) for g in match.groups())
    sign = -1 if hours < 0 else 1
    return repr(15 * sign * (abs(hours) + (minutes + seconds / 60) / 60))


def base60_to_degrees(match):
    text = match.groups()
    degrees, minutes, seconds = (float(g) for g in text[:3])
    zero_sign = float(text[3]) if text[3] is not None else 1
    negative = text[0].strip().startswith("-") or (degrees == 0 and zero_sign < 0)
    return repr((-1 if negative else 1) * (abs(degrees) + (minutes + seconds / 60) / 60))


def strip_comments(source):
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//[^\n]*", "", source)


def parse(source):
    body = strip_comments(source)
    start = body.index("ConstellationPoints")
    body = body[body.index("=", start) + 1:body.index("];", start) + 1]
    body = HOURS.sub(hours_to_degrees, body)
    body = DEGREES.sub(base60_to_degrees, body)
    # OpenSCAD allows a comma before a closing bracket; JSON does not
    body = re.sub(r",\s*\]", "]", body)
    return json.loads(body)


def toml_string(text):
    return json.dumps(text, ensure_ascii=False)


def to_toml(asterisms):
    out = [HEADER]

    for name, stars, lines in asterisms:
        names = [star_name for star_name, _ in stars]
        out.append("[[asterism]]")
        out.append("name = %s" % toml_string(name))
        out.append("stars = [")
        out += ["    { name = %s, ra = %.6f, dec = %.6f }," % (toml_string(star_name), ra, dec)
                for star_name, (ra, dec) in stars]
        out.append("]")
        out.append("lines = [")
        out += ["    [%s, %s]," % (toml_string(names[i]), toml_string(names[j])) for i, j in lines]
        out.append("]")
        out.append("")

    return "\n".join(out)


def main(model):
    with open(model, encoding="utf-8") as f:
        asterisms = parse(f.read())

    for name, stars, _ in asterisms:
        names = [star_name for star_name, _ in stars]
        twice = sorted({n for n in names if names.count(n) > 1})

        if twice:
            print("Asterisms: %s names %s twice; lines are written by name" % (name, ", ".join(twice)))
            return False

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    with open(os.path.join(root, OUTPUT), "w", encoding="utf-8", newline="\n") as f:
        f.write(to_toml(asterisms))

    stars = sum(len(a[1]) for a in asterisms)
    lines = sum(len(a[2]) for a in asterisms)
    print("Asterisms: %d asterisms, %d stars, %d lines written to %s" % (len(asterisms), stars, lines, OUTPUT))
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)

    sys.exit(0 if main(sys.argv[1]) else 1)
