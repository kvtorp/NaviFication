"""
The one reading of the definitions: the file type registry, the formats, the decisions and the source manifest, turned
into plain objects with every offset and size worked out, and every rule checked. Both projects' code generators build
on what this returns, so the two can never compute a layout differently.

Standard library only: it runs in PlatformIO's own Python as well as in the pipeline's.

    from navification.load import load
    definitions = load()                 # the definitions next to this package
    definitions.formats["star_positions"].record.size     # 20

A definition that breaks a rule raises DefinitionError, listing every problem found, not just the first.
"""

import os
import re
import tomllib
from collections import Counter
from dataclasses import dataclass, field

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Every header and record ends with the two bytes of its UBX checksum, which a definition does not declare
CHECKSUM_SIZE = 2

SCALAR_SIZES = {"u8": 1, "u16": 2, "u24": 3, "u32": 4, "i8": 1, "i16": 2, "i32": 4, "f32": 4, "f64": 8}
UNSIGNED = ("u8", "u16", "u24", "u32")

# The body numbers of the device (NaviPuter's stars_types.h): the solar system bodies below FIRST_STAR, star n as
# FIRST_STAR + n, and NO_BODY for none. So at most NO_BODY - FIRST_STAR stars, 127
FIRST_STAR = 128
NO_BODY = 255

# The copies of a data set are in folders 1 to MOST_COPIES: one digit
MOST_COPIES = 9

# The models a star can name, navification/models/<model>.py
MODELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")

MADE_BY = ("pipeline", "device")

# How a file is kept, by what its loss costs (NaviPuter info/file-hardening.md). A file the pipeline makes is a master,
# or background information; one the device makes is anything else
STORAGE = ("master", "disposable", "low_loss", "high_loss", "device", "history", "medium", "background")
PIPELINE_STORAGE = ("master", "background")
MEDIA = ("card", "flash")
SPANS = ("planets", "stars")

# The data set the device keeps in its flash (NaviPuter records.h): background information is never carried by it
FLASH_SET = "flash"
FILE_TYPE_FIELD = "file_type"

SNAKE = re.compile(r"^[a-z][a-z0-9_]*$")
UPPER_SNAKE = re.compile(r"^[A-Z][A-Z0-9_]*$")
SCALAR_TYPE = re.compile(r"^(u8|u16|u24|u32|i8|i16|i32|f32|f64)((?:\[[A-Za-z0-9_]+\])*)$")
ASCII_TYPE = re.compile(r"^ascii\[([A-Za-z0-9_]+)\]$")
DIMENSION = re.compile(r"\[([A-Za-z0-9_]+)\]")


class DefinitionError(Exception):
    """The definitions break one or more rules; the message lists them all."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("The definitions break their rules:\n" + "\n".join("- " + p for p in self.problems))


@dataclass(frozen=True)
class Field:
    name: str
    type: str               # as written, such as "f32[3][coefficients]"
    base: str               # the scalar type, or "ascii"
    dimensions: tuple       # array sizes, () for a scalar; an ascii field's length is in length
    length: int             # ascii only: the number of bytes
    offset: int
    size: int               # bytes, all elements
    key: bool
    unit: str

    @property
    def element_size(self):
        return self.length if self.base == "ascii" else SCALAR_SIZES[self.base]


@dataclass(frozen=True)
class Part:
    """A header or a record: its fields in order, then the checksum."""
    fields: tuple
    size: int               # the whole, checksum included

    def field(self, name):
        return next((f for f in self.fields if f.name == name), None)


@dataclass(frozen=True)
class Operand:
    kind: str               # "record", "header" or "number"
    name: str               # the field, for "record" and "header"
    value: int              # for "number"


@dataclass(frozen=True)
class IndexBound:
    """A key field that must stay below a product of header fields and numbers, such as day_offset < num_days."""
    field: str
    below: tuple            # of Operand, multiplied


@dataclass(frozen=True)
class IndexRule:
    """
    Where a record sits in its file, from its key fields and the header's fields: a sum of products, one key field in
    each, the slowest first, like the digits of a number. Every key field but the first must stay below the step of the
    term before it, its bound. A record whose index is right but whose key fields are not within their bounds belongs
    elsewhere: body 1, day 400 has the index of body 2, day 35 in a file of 365 days. With the bounds checked, a record
    has one place only.
    """
    text: str
    terms: tuple            # of tuples of Operand: the products that are summed
    bounds: tuple = ()      # of IndexBound, the key fields of every term but the first


@dataclass(frozen=True)
class FileType:
    id: int
    name: str
    file: str
    made_by: str
    format: str             # the format's name, "" for a device-only file
    storage: str            # one of STORAGE
    span: str = ""          # one of SPANS for a master covering a span of its set, "" for one the same in every set


@dataclass(frozen=True)
class Retired:
    id: int
    reason: str


@dataclass(frozen=True)
class Format:
    name: str
    file_type: FileType
    constants: dict
    header: Part
    record: Part
    index: IndexRule
    layout_of: str = ""     # the format whose layout this one has, under a file type of its own; "" for its own


@dataclass(frozen=True)
class Body:
    number: int
    name: str
    used: bool
    target: int             # NAIF id
    center: int             # NAIF id


@dataclass(frozen=True)
class Star:
    index: int
    name: str
    hip: int
    model: str              # "" for the catalogue's straight line


@dataclass(frozen=True)
class AsterismStar:
    name: str
    ra: float               # degrees, J2000
    dec: float


@dataclass(frozen=True)
class Asterism:
    """Lines that join stars into a shape the eye finds in the sky: a background for the device's planisphere."""
    name: str
    stars: tuple            # of AsterismStar
    lines: tuple            # pairs of indices into stars


@dataclass(frozen=True)
class JupiterMoon:
    number: int             # in an event's moon_bits
    name: str
    target: int             # NAIF id
    radius: float           # km


@dataclass(frozen=True)
class Eclipses:
    """How the eclipses of Jupiter's moons are found."""
    kernel: str             # the source key of the moons' kernel
    light: float            # the part of a moon's light left when it goes out or comes back
    limb_least: float       # arcseconds from the planet's edge, and degrees from the Sun: closer, it is not seen
    sun_least: float
    sun_radius: float       # km, as the planet's
    barycentre: int         # NAIF ids
    planet: int
    equatorial_radius: float
    polar_radius: float
    pole_ra: float          # degrees, J2000
    pole_dec: float
    map_edges: tuple        # the planet's radii, between the places of the map of the moons
    moons: tuple            # of JupiterMoon


@dataclass(frozen=True)
class Magnetic:
    """The magnetic model the card's magnetic.bin is made from (decisions/magnetic.toml)."""
    source: str             # the source key of the model's archive
    coefficients: str       # the coefficient file in the archive
    test_values: str        # NOAA's test values in the archive
    reference_radius: float     # km
    valid_years: float      # the model's span from its epoch
    test_field: float       # nT: how far the field may stray from the test values
    blackout_h: float       # nT: the horizontal field below which a compass is not to be trusted, and with care
    caution_h: float


@dataclass(frozen=True)
class DataSet:
    name: str
    planets_start: str      # ISO date, 1 January
    planets_years: int
    stars_start_year: int
    stars_years: int
    copies: int             # how many identical copies of the set are made, each in a numbered folder
    header_copies: int = 0  # how many copies of only the headers, each in a numbered folder in headers/
    medium: str = ""        # one of MEDIA: where the device keeps the set's copies
    built_from: str = ""    # the set the device builds this one from, on another medium; "" for none

    def same_span(self, other, span):
        """Whether this set and other cover the same span of a file following span (FileType.span): its header then the
        same in both"""
        if span == "planets":
            return (self.planets_start, self.planets_years) == (other.planets_start, other.planets_years)

        if span == "stars":
            return (self.stars_start_year, self.stars_years) == (other.stars_start_year, other.stars_years)

        return True


@dataclass(frozen=True)
class Checks:
    """How far the data of a set may stray, checked by the pipeline on every set it makes and by the device."""
    series_accuracy: float      # the planet series' largest error, a part of the body's distance from its centre
    star_smoothness: float      # arcseconds: the largest fourth difference of a star's yearly directions


@dataclass(frozen=True)
class Source:
    key: str
    file: str               # for a snapshot, a name with {date} in it, the date of the map
    url: str
    size: int               # none for a snapshot, which is taken afresh
    sha256: str
    collection: str = ""    # a snapshot for this collection, taken afresh at url
    kind: str = "osm"       # of a snapshot: "osm", the map as QLever holds it; "wikidata", the lighthouses' items


@dataclass(frozen=True)
class Collection:
    """
    A waypoint file the pipeline makes from open data, as background information (decisions/collections.toml): the
    places of a kind, in the world or within an area, with the index of their names, on the data sets that carry it.
    """
    name: str
    file: str               # its name on the card, a background waypoints file
    index: str              # the name index's, a background index
    source: str             # the key of its snapshot in sources.toml
    sets: tuple             # the data sets that carry it
    area: tuple             # (latitude, longitude) degrees, the corners of the polygon, in order; () for the world
    seamark_types: tuple    # OpenStreetMap seamark:type values taken
    structures: bool        # man_made=lighthouse taken too, where it shows a light
    same_place: float       # metres: a building and a light nearer than this are one place
    name_words: tuple = ()  # words taken out of a name, which the collection already says ("Faro", "Lighthouse")
    filler_words: tuple = ()    # small words taken out of a name wherever they are ("de", "of")
    place_words: tuple = ()     # words for a kind of place, put after the proper name ("Cabo", "Isla")
    shown_name: tuple = ()      # the name tags the name shown is taken from, the first a place has
    index_names: tuple = ()     # the name tags a place is found by: its own names and the English
    light_source: str = ""      # a Wikidata snapshot, whose light a lighthouse takes where the map shows none
    location_index: str = ""    # its location index's, a background location index
    location_lists: str = ""    # the lists the location index leads to
    landfall_range: float = 0   # nautical miles: a light seen this far is taken whatever else
    local_seamark_types: tuple = ()     # below it, these make a light a local aid, left out
    local_categories: tuple = ()
    local_characters: tuple = ()
    local_name_words: tuple = ()
    label: str = ""          # its short name on the device's screens, Light: a word of 1 to 5 letters
    mark: str = ""           # what a place of it is marked by in a list of places of every kind: *, or an icon
    lit: bool = False        # any element showing a light (a light's character on the map) taken too
    left_out_types: tuple = ()  # seamark types never taken, lit or not: the buoys but the cardinal marks
    beside: str = ""         # a collection whose places this one leaves to it: the navigational lights the lighthouses'
    tags: tuple = ()         # "key=value" tags whose elements are taken too: leisure=marina
    kind_words: tuple = ()   # ("key=value", word): what a place is, the first its group's tags have: Marina, Anchorage
    entrance_lights: tuple = ()     # collections whose places may be a harbour's entrance light, its position
    entrance_within: float = 0      # metres: how far from a harbour's middle its entrance light may be
    unnamed: str = "Light"   # the word a place with no name is called by, with its whole degrees: Light 54N132W
    index_unnamed: bool = True      # whether a place with no name is found by that name, else by its number alone
    radio_tags: tuple = ()   # the tags a place's VHF channel is read from, the first it has
    open_kinds: tuple = ()   # the kind_words of places with no entrance, given where they are: Anchorage
    title: str = ""          # what its places are, for the licences' README: the lighthouses of the world
    town_kinds: tuple = ()   # the place=* values of the towns near a place, for its name: city, town, village
    towns_within: float = 0  # metres: how far a town may be
    towns_count: int = 0     # the most towns taken near a place, the nearest
    entrance_words: tuple = ()      # words in a light's name that make it an entrance light, preferred: Bocana, Head
    merge_within: float = 0  # metres: places of the same name this near are one
    unindexed_kinds: tuple = ()     # the kind_words of places found by no name, seen near alone: Anchorage
    description_icons: tuple = ()   # (first words, icon): a place whose description begins so, marked by the icon
    listed_from: int = 1     # the shortest location hash its places are listed at in Nearby: the widest zoom its use needs
    far_points: tuple = ()   # (latitude, longitude): the sea's points farthest from its places, listing one at listed_from

    def contains(self, latitude, longitude):
        """Whether a place is inside the area, its edges straight in latitude and longitude; anywhere for the world."""
        if not self.area:
            return True

        within = False

        for (lat1, lon1), (lat2, lon2) in zip(self.area, self.area[1:] + self.area[:1]):
            if (lat1 > latitude) != (lat2 > latitude):
                crossing = lon1 + (latitude - lat1) * (lon2 - lon1) / (lat2 - lat1)
                within = within != (longitude < crossing)

        return within

    def meets(self, south, west, north, east):
        """Whether a box of latitude and longitude and the area share any place: a corner of one inside the other, or
        an edge of one crossing an edge of the other."""
        if not self.area:
            return True

        box = ((south, west), (south, east), (north, east), (north, west))

        if any(self.contains(*corner) for corner in box):
            return True

        if any(south <= lat <= north and west <= lon <= east for lat, lon in self.area):
            return True

        edges = list(zip(self.area, self.area[1:] + self.area[:1]))
        sides = list(zip(box, box[1:] + box[:1]))
        return any(segments_cross(a, b, c, d) for a, b in edges for c, d in sides)


def segments_cross(a, b, c, d):
    """Whether the segment a-b crosses the segment c-d, in the plane of latitude and longitude."""
    def turn(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    return turn(a, b, c) * turn(a, b, d) < 0 and turn(c, d, a) * turn(c, d, b) < 0


@dataclass(frozen=True)
class Definitions:
    root: str
    file_types: tuple       # the active ones, by id
    retired: tuple
    formats: dict           # name to Format
    bodies: tuple
    stars: tuple
    data_sets: tuple
    kernel: str             # the source key of the planetary ephemeris
    sources: dict           # key to Source
    checks: Checks
    revision: str = field(default="")
    asterisms: tuple = field(default=())
    eclipses: Eclipses = field(default=None)
    collections: tuple = field(default=())
    magnetic: Magnetic = field(default=None)
    reading: tuple = field(default=())

    def file_type(self, name):
        return next((t for t in self.file_types if t.name == name), None)


def read_toml(path, problems):
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as error:
        problems.append(f"{os.path.relpath(path)}: {error}")
        return {}


# ************** File types

@dataclass(frozen=True)
class Reading:
    """Text for people on the card alone, of no file type (file_types.toml, reading)."""
    folder: str             # under the card's navi folder
    files: tuple            # names, "*.txt" for any of that ending, "<collection>.csv" for each collection's
    made_by: str            # "pipeline" or "build"


READING_MADE_BY = ("pipeline", "build")


def load_reading(root, problems):
    data = read_toml(os.path.join(root, "file_types.toml"), problems)
    reading = []
    folders = set()

    for entry in data.get("reading", []):
        folder = entry.get("folder", "")
        files = entry.get("files", [])
        made_by = entry.get("made_by", "")

        if not folder or folder.startswith("/") or ".." in folder.split("/") or folder in folders:
            problems.append(f"file_types.toml: reading folder {folder!r} is empty, absolute, climbs out or is given "
                            f"twice")

        if not files or not all(isinstance(f, str) and f and "/" not in f for f in files):
            problems.append(f"file_types.toml: reading {folder}: files is a list of names, none with a folder")

        if made_by not in READING_MADE_BY:
            problems.append(f"file_types.toml: reading {folder} is made by {made_by!r}, not one of {READING_MADE_BY}")

        folders.add(folder)
        reading.append(Reading(folder, tuple(files), made_by))

    return tuple(reading)


def load_file_types(root, problems):
    data = read_toml(os.path.join(root, "file_types.toml"), problems)
    active = []
    retired = []
    ids = set()
    names = set()

    for entry in data.get("type", []):
        type_id = entry.get("id")

        if not isinstance(type_id, int) or not 1 <= type_id <= 255:
            problems.append(f"file_types.toml: id {type_id!r} is not 1 to 255 (0 is never assigned)")
            continue

        if type_id in ids:
            problems.append(f"file_types.toml: id {type_id} is given twice")
            continue

        ids.add(type_id)

        if "retired" in entry:
            extra = set(entry) - {"id", "retired"}

            if extra:
                problems.append(f"file_types.toml: retired id {type_id} also has {sorted(extra)}; it can never be "
                                f"assigned again")

            retired.append(Retired(type_id, str(entry["retired"])))
            continue

        name = entry.get("name", "")
        made_by = entry.get("made_by", "")

        if not UPPER_SNAKE.match(name):
            problems.append(f"file_types.toml: id {type_id} has name {name!r}, not UPPER_SNAKE_CASE")

        if name in names:
            problems.append(f"file_types.toml: name {name} is given twice")

        if made_by not in MADE_BY:
            problems.append(f"file_types.toml: {name} is made by {made_by!r}, not one of {MADE_BY}")

        if made_by == "pipeline" and not entry.get("format"):
            problems.append(f"file_types.toml: {name} is made by the pipeline, but names no format")

        storage = entry.get("storage", "")

        if storage not in STORAGE:
            problems.append(f"file_types.toml: {name} is kept as {storage!r}, not one of {STORAGE}")

        if (made_by == "pipeline") != (storage in PIPELINE_STORAGE):
            problems.append(f"file_types.toml: {name} is made by the {made_by} and kept as {storage!r}: the "
                            f"pipeline's files are masters or background, and only they")

        # Background files are named by their collections (decisions/collections.toml); every other file has its name
        if (storage == "background") == bool(entry.get("file", "")):
            problems.append(f"file_types.toml: {name}: a background file takes its name from its collection, and only "
                            f"it has none here")

        span = entry.get("span", "")

        if span and (span not in SPANS or storage != "master"):
            problems.append(f"file_types.toml: {name} follows the span {span!r}: a span is one of {SPANS}, and only a "
                            f"master's")

        names.add(name)
        active.append(FileType(type_id, name, entry.get("file", ""), made_by, entry.get("format", ""), storage, span))

    return tuple(sorted(active, key=lambda t: t.id)), tuple(sorted(retired, key=lambda r: r.id))


# ************** Formats

def parse_type(text, constants, where, problems):
    """The base, the array dimensions and the ascii length of a type, or None if it is not one."""
    ascii_match = ASCII_TYPE.match(text)

    if ascii_match:
        length = int(ascii_match.group(1)) if ascii_match.group(1).isdigit() else constants.get(ascii_match.group(1))

        if not isinstance(length, int) or length < 1:
            problems.append(f"{where}: ascii length {ascii_match.group(1)!r} is not a positive number or a constant")
            return None

        return "ascii", (), length

    scalar_match = SCALAR_TYPE.match(text)

    if not scalar_match:
        problems.append(f"{where}: type {text!r} is unknown")
        return None

    dimensions = []

    for dimension in DIMENSION.findall(scalar_match.group(2)):
        value = int(dimension) if dimension.isdigit() else constants.get(dimension)

        if not isinstance(value, int) or value < 1:
            problems.append(f"{where}: array size {dimension!r} is not a positive number or a constant")
            return None

        dimensions.append(value)

    return scalar_match.group(1), tuple(dimensions), 0


def load_part(entries, constants, where, problems):
    fields = []
    offset = 0
    names = set()

    for entry in entries:
        name = entry.get("name", "")
        here = f"{where} field {name!r}"

        if not SNAKE.match(name):
            problems.append(f"{here}: the name is not snake_case")

        if name in names:
            problems.append(f"{here}: the name is given twice")

        names.add(name)
        parsed = parse_type(entry.get("type", ""), constants, here, problems)

        if parsed is None:
            continue

        base, dimensions, length = parsed
        count = 1

        for dimension in dimensions:
            count *= dimension

        size = length if base == "ascii" else SCALAR_SIZES[base] * count
        fields.append(Field(name, entry["type"], base, dimensions, length, offset, size, bool(entry.get("key", False)),
                            entry.get("unit", "")))
        offset += size

    return Part(tuple(fields), offset + CHECKSUM_SIZE)


OPERAND = re.compile(r"^(?:(header)\.)?([a-z][a-z0-9_]*)$|^(\d+)$")


def parse_index(text, header, record, where, problems):
    terms = []

    for term_text in text.split("+"):
        operands = []

        for factor in term_text.split("*"):
            factor = factor.strip()
            match = OPERAND.match(factor)

            if not match:
                problems.append(f"{where}: {factor!r} in the index rule is not a field, header.field or a number")
                continue

            if match.group(3):
                operands.append(Operand("number", "", int(match.group(3))))
                continue

            kind = "header" if match.group(1) else "record"
            part = header if kind == "header" else record
            named = part.field(match.group(2))

            if named is None:
                problems.append(f"{where}: the index rule uses {factor}, which is not a {kind} field")
                continue

            if named.base not in UNSIGNED or named.dimensions:
                problems.append(f"{where}: the index rule uses {factor}, which is not an unsigned integer")

            if kind == "record" and not named.key:
                problems.append(f"{where}: the index rule uses {factor}, which is not a key field")

            operands.append(Operand(kind, named.name, 0))

        terms.append(tuple(operands))

    used = {o.name for term in terms for o in term if o.kind == "record"}

    for key in (f.name for f in record.fields if f.key):
        if key not in used:
            problems.append(f"{where}: key field {key} is not used by the index rule")

    return IndexRule(text, tuple(terms), index_bounds(terms, where, problems))


def index_bounds(terms, where, problems):
    """The bound of each key field but the first: the step of the term before it, divided by its own step."""
    keys = [[o for o in term if o.kind == "record"] for term in terms]

    if any(len(k) != 1 for k in keys):
        problems.append(f"{where}: each term of the index rule takes exactly one key field")
        return ()

    def step(term):
        return Counter((o.kind, o.name, o.value) for o in term if o.kind != "record")

    bounds = []

    for n in range(1, len(terms)):
        outer, inner = step(terms[n - 1]), step(terms[n])
        below = outer - inner

        if inner - outer or not below:
            problems.append(f"{where}: in the index rule, the step of {keys[n][0].name} does not divide that of "
                            f"{keys[n - 1][0].name}, so two records could share a place")
            continue

        bounds.append(IndexBound(keys[n][0].name, tuple(Operand(*k) for k in below.elements())))

    return tuple(bounds)


def load_format(root, name, file_types, problems):
    where = f"formats/{name}.toml"
    data = read_toml(os.path.join(root, "formats", name + ".toml"), problems)

    if not data:
        return None

    constants = data.get("constants", {})
    type_name = data.get("file_type", "")
    file_type = next((t for t in file_types if t.name == type_name), None)

    if file_type is None:
        problems.append(f"{where}: file_type {type_name!r} is not an active type in file_types.toml")
        return None

    if file_type.format != name:
        problems.append(f"{where}: is for {type_name}, but file_types.toml gives {type_name} the format "
                        f"{file_type.format!r}")

    # The layout of another format, under this file type: the same header and record, kept apart by the type id
    base_name = data.get("same_layout_as", "")

    if base_name:
        if set(data) - {"file_type", "same_layout_as"}:
            problems.append(f"{where}: has the layout of {base_name}, and nothing of its own but its file type")

        return ("same_layout_as", base_name, file_type)

    header = load_part(data.get("header", {}).get("fields", []), constants, where + " header", problems)
    record = load_part(data.get("record", {}).get("fields", []), constants, where + " record", problems)

    first = header.fields[0] if header.fields else None

    if first is None or first.name != FILE_TYPE_FIELD or first.type != "u8":
        problems.append(f"{where}: the header does not start with {FILE_TYPE_FIELD}, u8")

    keys = [f for f in record.fields if f.key]

    if not keys:
        problems.append(f"{where}: the record has no key field, so its position could not be read from it")

    index_text = data.get("record", {}).get("index", "")

    if not index_text:
        problems.append(f"{where}: the record has no index rule")
        return None

    index = parse_index(index_text, header, record, where, problems)

    return Format(name, file_type, dict(constants), header, record, index)


def load_formats(root, file_types, problems):
    formats = {}
    folder = os.path.join(root, "formats")
    files = sorted(f[:-5] for f in os.listdir(folder) if f.endswith(".toml")) if os.path.isdir(folder) else []

    derived = {}

    for name in files:
        loaded = load_format(root, name, file_types, problems)

        if isinstance(loaded, tuple):
            derived[name] = loaded
        elif loaded is not None:
            formats[name] = loaded

    for name, (_, base_name, file_type) in derived.items():
        base = formats.get(base_name)

        if base is None:
            problems.append(f"formats/{name}.toml: same_layout_as {base_name!r} is not a format with a layout of its "
                            f"own")
            continue

        formats[name] = Format(name, file_type, dict(base.constants), base.header, base.record, base.index, base_name)

    for file_type in file_types:
        if file_type.format and file_type.format not in files:
            problems.append(f"file_types.toml: {file_type.name} names format {file_type.format!r}, which has no "
                            f"file in formats/")

    return formats


# ************** Decisions

def unsigned_limit(part, name):
    named = part.field(name) if part else None
    return (1 << (8 * SCALAR_SIZES[named.base])) - 1 if named else None


def load_bodies(root, formats, problems):
    data = read_toml(os.path.join(root, "decisions", "bodies.toml"), problems)
    catalogue = formats.get("solar_catalogue")
    name_length = catalogue.record.field("name").length if catalogue and catalogue.record.field("name") else 16
    bodies = []

    for entry in data.get("body", []):
        body = Body(entry.get("number", -1), entry.get("name", ""), bool(entry.get("used", False)),
                    entry.get("target", -1), entry.get("center", -1))

        if not 0 <= body.number < FIRST_STAR:
            problems.append(f"decisions/bodies.toml: {body.name}: number {body.number} is not 0 to "
                            f"{FIRST_STAR - 1} (from {FIRST_STAR} the numbers are stars)")

        if not body.name or len(body.name.encode("ascii", "replace")) > name_length:
            problems.append(f"decisions/bodies.toml: name {body.name!r} is empty or longer than {name_length}")

        bodies.append(body)

    numbers = [b.number for b in bodies]

    if numbers != list(range(len(bodies))):
        problems.append(f"decisions/bodies.toml: the numbers {numbers} do not run 0, 1, 2 ... in order; the "
                        f"catalogue and ephemeris records are indexed by them")

    return tuple(bodies)


def load_stars(root, formats, problems):
    data = read_toml(os.path.join(root, "decisions", "stars.toml"), problems)
    catalogue = formats.get("star_catalogue")
    name_length = catalogue.record.field("star_name").length if catalogue and catalogue.record.field(
        "star_name") else 16
    limit = unsigned_limit(catalogue.header if catalogue else None, "num_stars") or 255
    stars = []
    names = set()

    for index, entry in enumerate(data.get("star", [])):
        star = Star(index, entry.get("name", ""), entry.get("hip", 0), entry.get("model", ""))

        if not star.name or not star.name.isascii() or len(star.name) > name_length:
            problems.append(f"decisions/stars.toml: name {star.name!r} is empty, not ascii or longer than "
                            f"{name_length}")

        if star.name in names:
            problems.append(f"decisions/stars.toml: {star.name} is given twice")

        if not isinstance(star.hip, int) or star.hip < 1:
            problems.append(f"decisions/stars.toml: {star.name} has no Hipparcos number")

        if star.model and not (SNAKE.match(star.model) and os.path.isfile(os.path.join(MODELS, star.model + ".py"))):
            problems.append(f"decisions/stars.toml: {star.name}: no model {star.model!r} in navification/models")

        names.add(star.name)
        stars.append(star)

    if len(stars) > limit:
        problems.append(f"decisions/stars.toml: {len(stars)} stars, the files hold at most {limit}")

    if len(stars) > NO_BODY - FIRST_STAR:
        problems.append(f"decisions/stars.toml: {len(stars)} stars, the device numbers star n as {FIRST_STAR} + n "
                        f"and {NO_BODY} is no body: at most {NO_BODY - FIRST_STAR}")

    return tuple(stars)


def load_asterisms(root, problems):
    """decisions/asterisms.toml: each star a direction, unique by name within its asterism, each line two of them."""
    data = read_toml(os.path.join(root, "decisions", "asterisms.toml"), problems)
    asterisms = []
    names = set()

    for entry in data.get("asterism", []):
        name = entry.get("name", "")
        where = f"decisions/asterisms.toml: {name or 'an asterism'}"
        stars = []
        index = {}

        if not name:
            problems.append(f"{where} has no name")

        if name in names:
            problems.append(f"{where} is given twice")

        names.add(name)

        for star in entry.get("stars", []):
            star_name, ra, dec = star.get("name", ""), star.get("ra"), star.get("dec")
            direction = isinstance(ra, (int, float)) and isinstance(dec, (int, float))

            if not star_name or star_name in index:
                problems.append(f"{where}: star {star_name!r} has no name, or is given twice")

            if not direction or not (0 <= ra < 360 and -90 <= dec <= 90):
                problems.append(f"{where}: {star_name} at ra {ra}, dec {dec} is not a direction")

            index[star_name] = len(stars)
            stars.append(AsterismStar(star_name, float(ra) if direction else 0.0, float(dec) if direction else 0.0))

        lines = []

        for line in entry.get("lines", []):
            joined = isinstance(line, list) and len(line) == 2 and all(n in index for n in line) and line[0] != line[1]

            if not joined:
                problems.append(f"{where}: line {line} does not join two of its stars")
                continue

            lines.append((index[line[0]], index[line[1]]))

        asterisms.append(Asterism(name, tuple(stars), tuple(lines)))

    return tuple(asterisms)


def load_eclipses(root, formats, sources, problems):
    where = "decisions/eclipses.toml"
    data = read_toml(os.path.join(root, "decisions", "eclipses.toml"), problems)
    layout = formats.get("jupiter_eclipses")
    most = layout.constants.get("moon_bits", 0) if layout else 0

    def positive(table, key, name):
        value = table.get(key)
        sound = isinstance(value, (int, float)) and value > 0

        if not sound:
            problems.append(f"{where}: {name} {value!r} is not a positive number")

        return float(value) if sound else 1.0

    if data.get("kernel") not in sources:
        problems.append(f"{where}: kernel {data.get('kernel')!r} is not a source in sources.toml")

    light = positive(data, "light", "light")

    if not light < 1:
        problems.append(f"{where}: light {light} is not a part of the moon's light, below 1")

    edges = tuple(data.get("map_edges", ()))

    if len(edges) != 3 or list(edges) != sorted(set(edges)) or not edges[0] > 0:
        problems.append(f"{where}: map_edges {list(edges)} are not three distances, each farther than the last")

    if not all(isinstance(data.get(key), (int, float)) for key in ("pole_ra", "pole_dec")):
        problems.append(f"{where}: pole_ra and pole_dec are not a direction")

    moons = tuple(JupiterMoon(entry.get("number", 0), entry.get("name", ""), entry.get("target", 0),
                              positive(entry, "radius", f"{entry.get('name', 'a moon')}: radius"))
                  for entry in data.get("moon", []))

    if [m.number for m in moons] != list(range(1, len(moons) + 1)) or len(moons) > most:
        problems.append(f"{where}: the moons' numbers do not run 1, 2, 3 ... in order, up to {most} at most, as the "
                        f"event's moon_bits hold")

    return Eclipses(data.get("kernel", ""), light, positive(data, "limb_least", "limb_least"),
                    positive(data, "sun_least", "sun_least"), positive(data, "sun_radius", "sun_radius"),
                    data.get("barycentre", 0), data.get("planet", 0),
                    positive(data, "equatorial_radius", "equatorial_radius"),
                    positive(data, "polar_radius", "polar_radius"),
                    data.get("pole_ra", 0.0), data.get("pole_dec", 0.0), edges, moons)


def load_generation(root, formats, sources, problems):
    data = read_toml(os.path.join(root, "decisions", "generation.toml"), problems)
    positions = formats.get("star_positions")
    ephemeris = formats.get("solar_ephemeris")
    years_limit = unsigned_limit(positions.header if positions else None, "num_years") or 255
    days_limit = unsigned_limit(ephemeris.header if ephemeris else None, "num_days") or 65535
    kernel = data.get("kernel", "")
    data_sets = []

    if kernel not in sources:
        problems.append(f"decisions/generation.toml: kernel {kernel!r} is not a source in sources.toml")

    for entry in data.get("set", []):
        planets = entry.get("planets", {})
        stars = entry.get("stars", {})
        data_set = DataSet(entry.get("name", ""), str(planets.get("from", "")), planets.get("years", 0),
                           stars.get("from_year", 0), stars.get("years", 0), entry.get("copies", 0),
                           entry.get("header_copies", 0), entry.get("medium", ""), entry.get("built_from", ""))

        if data_set.medium not in MEDIA:
            problems.append(f"decisions/generation.toml: set {data_set.name}: medium {data_set.medium!r} is not one of "
                            f"{MEDIA}")

        if not isinstance(data_set.copies, int) or not 1 <= data_set.copies <= MOST_COPIES:
            problems.append(f"decisions/generation.toml: set {data_set.name}: copies {data_set.copies!r} is not 1 to "
                            f"{MOST_COPIES}")

        if not isinstance(data_set.header_copies, int) or not 0 <= data_set.header_copies <= MOST_COPIES:
            problems.append(f"decisions/generation.toml: set {data_set.name}: header_copies "
                            f"{data_set.header_copies!r} is not 0 to {MOST_COPIES}")

        if not SNAKE.match(data_set.name):
            problems.append(f"decisions/generation.toml: set name {data_set.name!r} is not snake_case")

        if not re.match(r"^\d{4}-01-01$", data_set.planets_start):
            problems.append(f"decisions/generation.toml: set {data_set.name}: planets start {data_set.planets_start!r}"
                            f" is not a 1 January")

        if not 1 <= data_set.planets_years or data_set.planets_years * 366 > days_limit:
            problems.append(f"decisions/generation.toml: set {data_set.name}: {data_set.planets_years} years of "
                            f"planets do not fit the day count (at most {days_limit} days)")

        if not 1 <= data_set.stars_years <= years_limit:
            problems.append(f"decisions/generation.toml: set {data_set.name}: {data_set.stars_years} years of stars "
                            f"do not fit the year count (at most {years_limit})")

        data_sets.append(data_set)

    by_name = {s.name: s for s in data_sets}

    for data_set in data_sets:
        source = by_name.get(data_set.built_from)

        if data_set.built_from and (source is None or source.medium == data_set.medium or source.built_from):
            problems.append(f"decisions/generation.toml: set {data_set.name} is built from {data_set.built_from!r}: "
                            f"a set built from another is built from one on another medium, not itself built so")

    return tuple(data_sets), kernel, load_checks(data.get("checks", {}), problems)


def load_checks(data, problems):
    checks = Checks(data.get("series_accuracy", 0), data.get("star_smoothness", 0))

    for name in ("series_accuracy", "star_smoothness"):
        value = getattr(checks, name)

        if not isinstance(value, float) or not value > 0:
            problems.append(f"decisions/generation.toml: checks.{name} {value!r} is not a positive number with a point")

    return checks


# The kinds of snapshot: the map as QLever holds it, and the Wikidata items of its lighthouses (navification.fetch)
SNAPSHOT_KINDS = ("osm", "wikidata")


def load_sources(root, problems):
    data = read_toml(os.path.join(root, "sources.toml"), problems)
    sources = {}

    for key, entry in data.items():
        source = Source(key, entry.get("file", ""), entry.get("url", ""), entry.get("size", 0),
                        entry.get("sha256", "").lower(), entry.get("collection", ""), entry.get("kind", "osm"))

        if source.kind not in SNAPSHOT_KINDS:
            problems.append(f"sources.toml: {key}: kind {source.kind!r} is not one of {list(SNAPSHOT_KINDS)}")

        if not source.file or not source.url:
            problems.append(f"sources.toml: {key} has no file or no url")

        # A snapshot is taken afresh at every build, as the map is kept up: no size or hash, a file named by its date
        if source.collection and (source.size or source.sha256 or "{date}" not in source.file):
            problems.append(f"sources.toml: {key} is a snapshot, taken afresh: a file name with {{date}}, and no size "
                            f"or SHA-256")

        if not source.collection and not re.match(r"^[0-9a-f]{64}$", source.sha256):
            problems.append(f"sources.toml: {key} has no SHA-256 of 64 hex digits")

        sources[key] = source

    return sources


# ************** The magnetic model

def load_magnetic(root, formats, sources, problems):
    where = "decisions/magnetic.toml"
    data = read_toml(os.path.join(root, "decisions", "magnetic.toml"), problems)

    def positive(key):
        value = data.get(key)
        sound = isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0

        if not sound:
            problems.append(f"{where}: {key} {value!r} is not a positive number")

        return float(value) if sound else 1.0

    if "magnetic_model" not in formats:
        problems.append(f"{where}: there is no format magnetic_model for the file it makes")

    if data.get("source") not in sources:
        problems.append(f"{where}: source {data.get('source')!r} is not a source in sources.toml")

    for key in ("coefficients", "test_values"):
        if not isinstance(data.get(key), str) or not data.get(key):
            problems.append(f"{where}: {key} names no file in the source's archive")

    magnetic = Magnetic(data.get("source", ""), data.get("coefficients", ""), data.get("test_values", ""),
                        positive("reference_radius"), positive("valid_years"), positive("test_field"),
                        positive("blackout_h"), positive("caution_h"))

    if not magnetic.blackout_h < magnetic.caution_h:
        problems.append(f"{where}: blackout_h {magnetic.blackout_h} is not below caution_h {magnetic.caution_h}")

    return magnetic


# ************** Collections

# The marks a collection's places may have in a list of places of every kind (NaviPuter Nearby, Find): plain on the
# screen, no letter or digit, none the navigator's own waypoints have (a space)
MARKS = "*+#!%&^~"

# The device's own glyphs, drawn by the user (2026-12-19), a mark each: their code points, in Unicode's Private Use
# Area, as no font has them. NaviPuter's tools/make_navi_font.py puts each into the screen font from its
# assets/<name>.png, 10 by 18 px, white on black; a collection's mark may be one by its name
ICONS = {"lighthouse": 0xE000, "light": 0xE001, "anchor": 0xE002, "cardinal-N": 0xE003, "cardinal-E": 0xE004,
         "cardinal-S": 0xE005, "cardinal-W": 0xE006}


def mark_text(mark):
    """The text a mark is shown as: its character, or its icon's."""
    return chr(ICONS[mark]) if mark in ICONS else mark


def load_collections(root, file_types, data_sets, sources, problems):
    where = "decisions/collections.toml"
    data = read_toml(os.path.join(root, "decisions", "collections.toml"), problems)
    set_names = {s.name for s in data_sets}
    type_files = {t.file for t in file_types}
    collections = []

    for entry in data.get("collection", []):
        collection = Collection(entry.get("name", ""), entry.get("file", ""), entry.get("index", ""),
                                entry.get("source", ""), tuple(entry.get("sets", [])),
                                tuple(tuple(c) for c in entry.get("area", [])), tuple(entry.get("seamark_types", [])),
                                bool(entry.get("structures", False)), entry.get("same_place", 0),
                                tuple(entry.get("name_words", [])), tuple(entry.get("filler_words", [])),
                                tuple(entry.get("place_words", [])), tuple(entry.get("shown_name", [])),
                                tuple(entry.get("index_names", [])), entry.get("light_source", ""),
                                entry.get("location_index", ""), entry.get("location_lists", ""),
                                entry.get("landfall_range", 0), tuple(entry.get("local_seamark_types", [])),
                                tuple(entry.get("local_categories", [])), tuple(entry.get("local_characters", [])),
                                tuple(entry.get("local_name_words", [])), entry.get("label", ""),
                                entry.get("mark", ""), bool(entry.get("lit", False)),
                                tuple(entry.get("left_out_types", [])), entry.get("beside", ""),
                                tuple(entry.get("tags", [])), tuple(tuple(k) for k in entry.get("kind_words", [])),
                                tuple(entry.get("entrance_lights", [])), entry.get("entrance_within", 0),
                                entry.get("unnamed", "Light"), bool(entry.get("index_unnamed", True)),
                                tuple(entry.get("radio_tags", [])), tuple(entry.get("open_kinds", [])),
                                entry.get("title", ""), tuple(entry.get("town_kinds", [])),
                                entry.get("towns_within", 0), entry.get("towns_count", 0),
                                tuple(entry.get("entrance_words", [])), entry.get("merge_within", 0),
                                tuple(entry.get("unindexed_kinds", [])),
                                tuple(tuple(p) for p in entry.get("description_icons", [])),
                                entry.get("listed_from", 1), tuple(tuple(p) for p in entry.get("far_points", [])))
        what = f"{where}: {collection.name or '(no name)'}"

        if not SNAKE.match(collection.name):
            problems.append(f"{what}: the name is not snake_case")

        if not re.match(r"^[a-z0-9-]{1,24}\.bin$", collection.file) or collection.file in type_files:
            problems.append(f"{what}: file {collection.file!r} is not a short .bin name of its own")

        # A collection without a name index is not looked up by name, only seen near (the user, 2026-12-19: the
        # navigational lights)
        if collection.index and (not re.match(r"^[a-z0-9-]{1,24}\.idx$", collection.index)
                                 or collection.index in type_files):
            problems.append(f"{what}: index {collection.index!r} is not a short .idx name of its own")

        if not re.match(r"^[a-z0-9-]{1,24}\.idx$", collection.location_index) or collection.location_index in type_files:
            problems.append(f"{what}: location_index {collection.location_index!r} is not a short .idx name of its own")

        if not re.match(r"^[a-z0-9-]{1,24}\.bin$", collection.location_lists) or collection.location_lists in type_files:
            problems.append(f"{what}: location_lists {collection.location_lists!r} is not a short .bin name of its own")

        if not re.match(r"^[A-Z][a-z]{0,4}$", str(collection.label)):
            problems.append(f"{what}: label {collection.label!r} is not a capitalised word of 1 to 5 letters, for the "
                            f"device's short names (Light idx)")

        plain = isinstance(collection.mark, str) and len(collection.mark) == 1 and collection.mark in MARKS
        if not plain and collection.mark not in ICONS:
            problems.append(f"{what}: mark {collection.mark!r} is neither one of {MARKS}, a character the screen "
                            f"shows plainly that is no letter or digit, as a name begins with one, nor an icon of "
                            f"{sorted(ICONS)}")

        source = sources.get(collection.source)

        if source is None or source.collection != collection.name or source.kind != "osm":
            problems.append(f"{what}: source {collection.source!r} is not a snapshot of the map for it in sources.toml")

        lights = sources.get(collection.light_source)

        if collection.light_source and (lights is None or lights.collection != collection.name
                                        or lights.kind != "wikidata"):
            problems.append(f"{what}: light_source {collection.light_source!r} is not a Wikidata snapshot for it in "
                            f"sources.toml")

        if not collection.sets or not set(collection.sets) <= set_names:
            problems.append(f"{what}: sets {list(collection.sets)} are not data sets of generation.toml")

        # Background information: on the card alone, never in the flash
        if FLASH_SET in collection.sets:
            problems.append(f"{what}: carried by the {FLASH_SET} set, but background information is never in the "
                            f"flash")

        corners_valid = all(len(c) == 2 and -90 <= c[0] <= 90 and -180 <= c[1] <= 180 for c in collection.area)

        if (collection.area and len(collection.area) < 3) or not corners_valid:
            problems.append(f"{what}: the area is not three or more (latitude, longitude) corners, nor left out for "
                            f"the world")

        if not isinstance(collection.landfall_range, (int, float)) or not 0 <= collection.landfall_range <= 40:
            problems.append(f"{what}: landfall_range {collection.landfall_range!r} is not 0 to 40 nautical miles")

        if set(collection.local_seamark_types) & set(collection.seamark_types):
            problems.append(f"{what}: a seamark type both taken and a local aid")

        for kind in ("name_words", "filler_words", "place_words", "shown_name", "index_names", "local_seamark_types",
                     "local_categories", "local_characters", "local_name_words"):
            if not all(isinstance(w, str) and w and " " not in w for w in getattr(collection, kind)):
                problems.append(f"{what}: {kind} are not single words")

        if collection.index and (not collection.shown_name
                                 or not set(collection.shown_name) <= set(collection.index_names)):
            problems.append(f"{what}: no shown_name, or one not among the index_names, so not found by its name")

        if not collection.seamark_types and not collection.structures and not collection.lit and not collection.tags:
            problems.append(f"{what}: takes nothing, neither seamark types nor structures, lights nor tags")

        tag_pattern = re.compile(r"^[a-z_:0-9]+=[A-Za-z_0-9:;-]+$")

        if not all(isinstance(t, str) and tag_pattern.match(t) for t in collection.tags):
            problems.append(f"{what}: tags are not key=value")

        if not all(len(k) == 2 and tag_pattern.match(str(k[0])) and isinstance(k[1], str) and 0 < len(k[1]) <= 12
                   for k in collection.kind_words):
            problems.append(f"{what}: kind_words are not (key=value, a word of at most 12 characters)")

        if not isinstance(collection.title, str) or not 0 < len(collection.title) <= 80:
            problems.append(f"{what}: no title, what its places are, of at most 80 characters")

        if not set(collection.open_kinds) <= {w for _, w in collection.kind_words}:
            problems.append(f"{what}: open_kinds are not among its kind_words")

        if not set(collection.unindexed_kinds) <= {w for _, w in collection.kind_words}:
            problems.append(f"{what}: unindexed_kinds are not among its kind_words")

        from navification.location_hash import LENGTH

        if not (isinstance(collection.listed_from, int) and 1 <= collection.listed_from <= LENGTH):
            problems.append(f"{what}: listed_from {collection.listed_from!r} is not a length of the hash, 1 to {LENGTH}")

        for point in collection.far_points:
            if len(point) != 2 or not -90 <= point[0] <= 90 or not -180 <= point[1] <= 180:
                problems.append(f"{what}: far_points {list(point)} is not a latitude and a longitude")

        for pair in collection.description_icons:
            sound = len(pair) == 2 and isinstance(pair[0], str) and pair[0].strip() == pair[0] != ""
            if not sound or pair[1] not in ICONS:
                problems.append(f"{what}: description_icons {list(pair)} is not a description's first words and an "
                                f"icon of {sorted(ICONS)}")

        if set(collection.left_out_types) & set(collection.seamark_types):
            problems.append(f"{what}: a seamark type both taken and left out")

        if not re.match(r"^[A-Z][A-Za-z]{0,7}$", str(collection.unnamed)):
            problems.append(f"{what}: unnamed {collection.unnamed!r} is not a capitalised word of at most 8 letters")

        if collection.entrance_lights and not (isinstance(collection.entrance_within, (int, float))
                                               and 0 < collection.entrance_within <= 5000):
            problems.append(f"{what}: entrance_within {collection.entrance_within!r} is not 1 to 5000 metres")

        if collection.town_kinds and not (isinstance(collection.towns_within, (int, float))
                                          and 0 < collection.towns_within <= 20000
                                          and isinstance(collection.towns_count, int) and 0 < collection.towns_count <= 10):
            problems.append(f"{what}: towns_within is not 1 to 20000 metres, or towns_count not 1 to 10")

        if not all(isinstance(w, str) and re.match(r"^[a-z]+$", w) for w in collection.town_kinds):
            problems.append(f"{what}: town_kinds are not place=* values")

        if not all(isinstance(w, str) and w and " " not in w for w in collection.entrance_words):
            problems.append(f"{what}: entrance_words are not single words")

        if not isinstance(collection.merge_within, (int, float)) or not 0 <= collection.merge_within <= 10000:
            problems.append(f"{what}: merge_within {collection.merge_within!r} is not 0 to 10000 metres")

        if not isinstance(collection.same_place, (int, float)) or not 0 < collection.same_place <= 1000:
            problems.append(f"{what}: same_place {collection.same_place!r} is not 1 to 1000 metres")

        collections.append(collection)

    files = Counter(f for c in collections for f in (c.file, c.index, c.location_index, c.location_lists) if f)
    problems += [f"{where}: file {name} is given twice" for name, count in files.items() if count > 1]

    names = [c.name for c in collections]

    # A collection's beside and entrance lights come before it, as the pipeline makes them in order
    for number, collection in enumerate(collections):
        before = set(names[:number])

        for other in ([collection.beside] if collection.beside else []) + list(collection.entrance_lights):
            if other not in before:
                problems.append(f"{where}: {collection.name}: {other!r} is no collection before it")

    marks = Counter(c.mark for c in collections)
    problems += [f"{where}: mark {mark} is given twice" for mark, count in marks.items() if count > 1]
    labels = Counter(c.label for c in collections)
    problems += [f"{where}: label {label} is given twice" for label, count in labels.items() if count > 1]

    for source in sources.values():
        if source.collection and source.collection not in {c.name for c in collections}:
            problems.append(f"sources.toml: {source.key} is a snapshot for no collection {source.collection!r}")

    return tuple(collections)


# ************** All

def revision_of(root):
    """The commit the definitions are at, for the generated files' heading; "" when not a git checkout."""
    head = os.path.join(root, ".git")

    # A submodule's .git is a file naming the real folder
    if os.path.isfile(head):
        with open(head, encoding="utf-8") as f:
            line = f.read().strip()
        head = os.path.normpath(os.path.join(root, line[len("gitdir:"):].strip()))

    head_file = os.path.join(head, "HEAD")

    if not os.path.isfile(head_file):
        return ""

    with open(head_file, encoding="utf-8") as f:
        ref = f.read().strip()

    if not ref.startswith("ref:"):
        return ref[:12]

    ref_file = os.path.join(head, ref[4:].strip())

    if os.path.isfile(ref_file):
        with open(ref_file, encoding="utf-8") as f:
            return f.read().strip()[:12]

    packed = os.path.join(head, "packed-refs")

    if os.path.isfile(packed):
        with open(packed, encoding="utf-8") as f:
            for line in f:
                if line.strip().endswith(ref[4:].strip()):
                    return line.split()[0][:12]

    return ""


def load(root=ROOT):
    problems = []
    file_types, retired = load_file_types(root, problems)
    formats = load_formats(root, file_types, problems)
    sources = load_sources(root, problems)
    bodies = load_bodies(root, formats, problems)
    stars = load_stars(root, formats, problems)
    data_sets, kernel, checks = load_generation(root, formats, sources, problems)
    asterisms = load_asterisms(root, problems)
    eclipses = load_eclipses(root, formats, sources, problems)
    collections = load_collections(root, file_types, data_sets, sources, problems)
    magnetic = load_magnetic(root, formats, sources, problems)
    reading = load_reading(root, problems)

    if problems:
        raise DefinitionError(problems)

    return Definitions(root, file_types, retired, formats, bodies, stars, data_sets, kernel, sources, checks,
                       revision_of(root), asterisms, eclipses, collections, magnetic, reading)


if __name__ == "__main__":
    loaded = load()
    print(f"NaviFication at {loaded.revision or 'no commit'}: {len(loaded.file_types)} file types "
          f"({len(loaded.retired)} retired), {len(loaded.formats)} formats, {len(loaded.bodies)} bodies, "
          f"{len(loaded.stars)} stars, {len(loaded.data_sets)} data sets, {len(loaded.sources)} sources, "
          f"{len(loaded.asterisms)} asterisms, {len(loaded.eclipses.moons)} moons of Jupiter, "
          f"{len(loaded.collections)} collections, the magnetic model from {loaded.magnetic.source}, "
          f"{len(loaded.reading)} folders of reading on the card")

    for loaded_format in loaded.formats.values():
        print(f"  {loaded_format.name}: type {loaded_format.file_type.id}, header {loaded_format.header.size} bytes, "
              f"record {loaded_format.record.size} bytes, index {loaded_format.index.text}")
