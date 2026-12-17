"""
The source cache: each source file of sources.toml downloaded once into a local folder outside every repository, and
used only when its size and SHA-256 are the ones recorded. A file that does not match is never used.

    from navification.fetch import source_path
    kernel = source_path("de440")        # the checked file, downloaded first if it is not in the cache

From the command line:

    python -m navification.fetch                      check every source in the cache, downloading what is missing
    python -m navification.fetch --seed de440 PATH    put a copy you already have into the cache, if it matches
    python -m navification.fetch --snapshot KEY       take a new snapshot of OpenStreetMap for a collection

The cache is NAVIFICATION_CACHE if set, else .navification/cache in the home folder. Standard library only.

A snapshot (a source with a collection) is OpenStreetMap as it was on the day: it cannot be downloaded again, as the
map changes. --snapshot asks QLever, the University of Freiburg's SPARQL engine over the whole planet, for every
element of the collection's kinds, keeps those whose centre lies in the bounding box of its area, and writes them as
canonical JSON, every element sorted, so that the same map gives the same bytes. The whole planet takes seconds, as
QLever holds it indexed; Overpass, tile by tile, took two hours on a good night, and is overloaded since. If they are
the bytes recorded, the snapshot goes into the cache; if not, it is kept beside them under the day's name, and the
lines to record it in sources.toml are printed, with the date of the map QLever holds. The map is OpenStreetMap's,
under the ODbL: see sources.toml. Never a server in Russia, by the project's choice: none is needed.
"""

import datetime
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.parse
import urllib.request

from navification.load import load

CHUNK = 1 << 20

# A snapshot's queries: the time QLever is given, the tries before giving up, and who asks
SNAPSHOT_TIMEOUT = 300
SNAPSHOT_TRIES = 4
SNAPSHOT_AGENT = "NaviFication/1 (open data for a navigation instrument)"

# OpenStreetMap in osm2rdf's RDF, as QLever holds it: an element is <https://www.openstreetmap.org/node/ID>, a tag a
# predicate under TAG_KEY, the key percent-encoded where it must be
TAG_KEY = "https://www.openstreetmap.org/wiki/Key:"
ELEMENT = "https://www.openstreetmap.org/"
SPARQL_PREFIXES = ("PREFIX osmkey: <https://www.openstreetmap.org/wiki/Key:> "
                   "PREFIX geo: <http://www.opengis.net/ont/geosparql#> "
                   "PREFIX geof: <http://www.opengis.net/def/function/geosparql/> ")
POSITION_DECIMALS = 7       # OpenStreetMap's own precision, about a centimetre


class SourceError(Exception):
    pass


def cache_folder():
    return os.environ.get("NAVIFICATION_CACHE") or os.path.join(os.path.expanduser("~"), ".navification", "cache")


def digest(path):
    hasher = hashlib.sha256()

    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            hasher.update(chunk)

    return hasher.hexdigest()


def matches(path, source):
    return os.path.isfile(path) and os.path.getsize(path) == source.size and digest(path) == source.sha256


def place(candidate, source, target):
    """Moves a candidate file into the cache if it matches the source; a candidate that does not is deleted."""
    if not matches(candidate, source):
        os.remove(candidate)
        raise SourceError(f"{source.key}: the file does not have the size {source.size} and SHA-256 "
                          f"{source.sha256} recorded in sources.toml")

    os.replace(candidate, target)
    return target


def fill(folder, source, copy):
    """A new candidate file in the cache folder, filled by copy(file object); nothing is left behind if that fails."""
    handle, candidate = tempfile.mkstemp(dir=folder, prefix=source.file + ".", suffix=".part")

    try:
        with os.fdopen(handle, "wb") as out:
            copy(out)
    except BaseException:
        os.remove(candidate)
        raise

    return candidate


def download(source, folder):
    def copy(out):
        with urllib.request.urlopen(source.url) as response:
            shutil.copyfileobj(response, out, CHUNK)

    return fill(folder, source, copy)


def source_path(key, definitions=None):
    """The path of a checked copy of the source, downloading it into the cache first when it is not there."""
    definitions = definitions or load()
    source = definitions.sources.get(key)

    if source is None:
        raise SourceError(f"{key} is not a source in sources.toml")

    folder = cache_folder()
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, source.file)

    if matches(target, source):
        return target

    if source.collection:
        raise SourceError(f"{key}: the snapshot {source.file} is not in the cache, and a snapshot cannot be downloaded "
                          f"again. Seed it from a copy, or take a new one (--snapshot {key}) and record it")

    print(f"Downloading {source.key} from {source.url}", file=sys.stderr)
    return place(download(source, folder), source, target)


def seed(key, path, definitions=None):
    """Copies a file you already have into the cache, if it is the source recorded."""
    definitions = definitions or load()
    source = definitions.sources.get(key)

    if source is None:
        raise SourceError(f"{key} is not a source in sources.toml")

    if not os.path.isfile(path):
        raise SourceError(f"{key}: no file {path}")

    folder = cache_folder()
    os.makedirs(folder, exist_ok=True)

    def copy(out):
        with open(path, "rb") as source_file:
            shutil.copyfileobj(source_file, out, CHUNK)

    return place(fill(folder, source, copy), source, os.path.join(folder, source.file))


def selection(collection):
    """The SPARQL pattern of a collection's elements: its seamark types, and its structures if taken."""
    kinds = [f'{{ ?o osmkey:seamark:type "{kind}" }}' for kind in collection.seamark_types]

    if collection.structures:
        kinds.append('{ ?o osmkey:man_made "lighthouse" }')

    return " UNION ".join(kinds)


def qlever(url, query):
    """QLever's rows for a SELECT query, tried again while the server is busy."""
    request = urllib.request.Request(url, data=urllib.parse.urlencode({"query": query}).encode(),
                                     headers={"User-Agent": SNAPSHOT_AGENT,
                                              "Accept": "application/sparql-results+json"})

    for attempt in range(SNAPSHOT_TRIES):
        try:
            with urllib.request.urlopen(request, timeout=SNAPSHOT_TIMEOUT) as response:
                return json.load(response)["results"]["bindings"]
        except (OSError, ValueError, KeyError) as error:
            print(f"  QLever busy ({error}), again in {30 * (attempt + 1)} s", file=sys.stderr)
            time.sleep(30 * (attempt + 1))

    raise SourceError("QLever did not answer")


def map_date(url):
    """What QLever says of the map it holds: the planet file and the updates until when."""
    request = urllib.request.Request(url + "?cmd=stats", headers={"User-Agent": SNAPSHOT_AGENT})

    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response).get("name-index", "unknown")


def element_of(iri):
    """(type, id) of an element's IRI, as https://www.openstreetmap.org/way/30238329."""
    kind, number = iri[len(ELEMENT):].split("/")
    return kind, int(number)


def centre_of(wkt):
    """(latitude, longitude) of a WKT point, which gives longitude first."""
    longitude, latitude = wkt[wkt.index("(") + 1:wkt.index(")")].split()
    return round(float(latitude), POSITION_DECIMALS), round(float(longitude), POSITION_DECIMALS)


def snapshot_elements(url, collection):
    """
    Every element of the collection's kinds whose centre lies in the bounding box of its area, with its tags. The
    centre is the centroid of the element's geometry: a node's own position, the middle of a building's outline.
    """
    latitudes = [c[0] for c in collection.area]
    longitudes = [c[1] for c in collection.area]
    south, north, west, east = min(latitudes), max(latitudes), min(longitudes), max(longitudes)
    pattern = selection(collection)
    centres = qlever(url, SPARQL_PREFIXES + f"SELECT DISTINCT ?o ?c WHERE {{ {pattern} ?o geo:hasGeometry ?g . "
                                            f"?g geo:asWKT ?w . BIND(geof:centroid(?w) AS ?c) }}")
    elements = {}

    for row in centres:
        latitude, longitude = centre_of(row["c"]["value"])

        if south <= latitude <= north and west <= longitude <= east:
            kind, number = element_of(row["o"]["value"])
            elements[(kind, number)] = {"type": kind, "id": number, "lat": latitude, "lon": longitude, "tags": {}}

    tags = qlever(url, SPARQL_PREFIXES + f"SELECT DISTINCT ?o ?k ?v WHERE {{ {pattern} ?o ?k ?v . "
                                         f'FILTER(STRSTARTS(STR(?k), "{TAG_KEY}")) }}')

    for row in tags:
        element = elements.get(element_of(row["o"]["value"]))

        if element is not None:
            element["tags"][urllib.parse.unquote(row["k"]["value"][len(TAG_KEY):])] = row["v"]["value"]

    print(f"  {len(centres)} elements on the planet, {len(elements)} in the box", file=sys.stderr)
    return [elements[k] for k in sorted(elements)]


def canonical(elements):
    """The snapshot's bytes: each element with its type, id, position and tags, keys sorted, one element a line."""
    lines = []

    for element in elements:
        kept = {"type": element["type"], "id": element["id"], "lat": element["lat"], "lon": element["lon"],
                "tags": element["tags"]}
        lines.append(json.dumps(kept, sort_keys=True, ensure_ascii=False, separators=(",", ":")))

    return ("[\n" + ",\n".join(lines) + "\n]\n").encode("utf-8")


def take_snapshot(key, definitions=None):
    """A new snapshot of the source's collection; into the cache if it is the one recorded, else beside it."""
    definitions = definitions or load()
    source = definitions.sources.get(key)

    if source is None or not source.collection:
        raise SourceError(f"{key} is not a snapshot in sources.toml")

    collection = next(c for c in definitions.collections if c.name == source.collection)
    data = canonical(snapshot_elements(source.url, collection))
    folder = cache_folder()
    os.makedirs(folder, exist_ok=True)
    sha256 = hashlib.sha256(data).hexdigest()

    if len(data) == source.size and sha256 == source.sha256:
        target = os.path.join(folder, source.file)
        print(f"{key}: the snapshot recorded, unchanged")
    else:
        name = f"osm-{collection.name.replace('_', '-')}-{datetime.date.today().isoformat()}.json"
        target = os.path.join(folder, name)
        print(f"{key}: a new snapshot of {map_date(source.url)}. To use it, record in sources.toml:\n"
              f'file = "{os.path.basename(target)}"\nsize = {len(data)}\nsha256 = "{sha256}"')

    with open(target + ".part", "wb") as out:
        out.write(data)

    os.replace(target + ".part", target)
    return target


def main(arguments):
    definitions = load()

    if arguments[:1] == ["--seed"] and len(arguments) == 3:
        print(seed(arguments[1], arguments[2], definitions))
        return 0

    if arguments[:1] == ["--snapshot"] and len(arguments) == 2:
        print(take_snapshot(arguments[1], definitions))
        return 0

    if arguments:
        print(__doc__)
        return 2

    for key, source in definitions.sources.items():
        if source.collection and not matches(os.path.join(cache_folder(), source.file), source):
            print(f"{key}: a snapshot not in the cache; seed it, or take a new one with --snapshot {key}")
            continue

        print(f"{key}: {source_path(key, definitions)}")

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except SourceError as error:
        sys.exit(str(error))
