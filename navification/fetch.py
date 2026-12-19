"""
The source cache: each source file of sources.toml downloaded once into a local folder outside every repository, and
used only when its size and SHA-256 are the ones recorded. A file that does not match is never used.

    from navification.fetch import source_path
    kernel = source_path("de440")        # the checked file, downloaded first if it is not in the cache

From the command line:

    python -m navification.fetch                      check every source in the cache, downloading what is missing
    python -m navification.fetch --seed de440 PATH    put a copy you already have into the cache, if it matches
    python -m navification.fetch --snapshot KEY       take a fresh snapshot for a collection: of the map, or Wikidata

The cache is NAVIFICATION_CACHE if set, else .navification/cache in the home folder. Standard library only.

A snapshot (a source with a collection) is OpenStreetMap as it was on the day. The map is kept up, so a snapshot is
taken afresh at every build (snapshot_path): QLever, the University of Freiburg's SPARQL engine over the whole planet,
is asked for every element of the collection's kinds, those whose centre lies in the bounding box of its area kept,
or all for a collection of the world, and they are written as canonical JSON, every element sorted, so that the same
map gives the same bytes. The whole planet takes seconds. The file is named by the date of the map QLever holds. When
QLever cannot be reached, the latest snapshot in the cache is taken, and that is said: a build is never stopped by it.
The snapshot a set was made from is kept beside the set, by NaviMeris. The map is OpenStreetMap's, under the ODbL: see
sources.toml. Never a server in Russia, by the project's choice: none is needed.
"""

import datetime
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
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
        raise SourceError(f"{key}: a snapshot, taken afresh: snapshot_path({key!r})")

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
    """
    The SPARQL pattern of a collection's elements: its seamark types, its structures if taken, the elements showing a
    light if it takes them (a light's character, of the one light or the first), and its tags.
    """
    kinds = [f'{{ ?o osmkey:seamark:type "{kind}" }}' for kind in collection.seamark_types]

    if collection.structures:
        kinds.append('{ ?o osmkey:man_made "lighthouse" }')

    if collection.lit:
        kinds += ["{ ?o osmkey:seamark:light:character ?lit }", "{ ?o osmkey:seamark:light:1:character ?lit }"]

    for tag in collection.tags:
        key, value = tag.split("=", 1)
        kinds.append(f'{{ ?o osmkey:{key} "{value}" }}')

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
    """The date of the map QLever holds, YYYY-MM-DD: the day its updates run until, else the planet file's."""
    request = urllib.request.Request(url + "?cmd=stats", headers={"User-Agent": SNAPSHOT_AGENT})

    with urllib.request.urlopen(request, timeout=60) as response:
        name = json.load(response).get("name-index", "")

    updated = re.search(r"until (\d{4}-\d{2}-\d{2})", name)
    planet = re.search(r"planet-(\d{2})(\d{2})(\d{2})", name)

    if updated:
        return updated.group(1)

    if planet:
        return f"20{planet.group(1)}-{planet.group(2)}-{planet.group(3)}"

    return datetime.date.today().isoformat()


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
    Every element of the collection's kinds whose centre lies in the bounding box of its area, or anywhere for a
    collection of the world, with its tags. The centre is the centroid of the element's geometry: a node's own
    position, the middle of a building's outline.
    """
    latitudes = [c[0] for c in collection.area] or [-90, 90]
    longitudes = [c[1] for c in collection.area] or [-180, 180]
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

    if collection.town_kinds:
        near_towns(url, collection, pattern, elements)

    return [elements[k] for k in sorted(elements)]


# QLever's spatial search (https://github.com/ad-freiburg/qlever/wiki/GeoSPARQL-support-in-QLever): the nearest of one
# set of geometries to each of another
SPATIAL_SEARCH = "https://qlever.cs.uni-freiburg.de/spatialSearch/"


def near_towns(url, collection, pattern, elements):
    """
    Each element's towns, for its name (decisions/collections.toml, town_kinds): the towns_count nearest within
    towns_within, as [name, kind, metres], the nearest first, in its "towns"; none, [], where none is near.
    """
    kinds = " ".join(f'"{kind}"' for kind in collection.town_kinds)
    query = (SPARQL_PREFIXES + f"PREFIX qlss: <{SPATIAL_SEARCH}> "
             f"SELECT DISTINCT ?o ?name ?kind ?km WHERE {{ {pattern} ?o geo:hasGeometry ?g . ?g geo:asWKT ?w . "
             f"BIND(geof:centroid(?w) AS ?c) "
             f"SERVICE qlss: {{ _:config qlss:algorithm qlss:s2 ; qlss:left ?c ; qlss:right ?tc ; "
             f"qlss:numNearestNeighbors {collection.towns_count} ; qlss:maxDistance {int(collection.towns_within)} ; "
             f"qlss:payload ?name, ?kind ; qlss:bindDistance ?km . "
             f"{{ ?t osmkey:place ?kind . VALUES ?kind {{ {kinds} }} ?t osmkey:name ?name . "
             f"?t geo:hasGeometry ?tg . ?tg geo:asWKT ?tc }} }} }}")
    rows = qlever(url, query)

    for element in elements.values():
        element["towns"] = []

    for row in rows:
        element = elements.get(element_of(row["o"]["value"]))

        if element is not None:
            metres = round(float(row["km"]["value"]) * 1000)
            element["towns"].append([row["name"]["value"], row["kind"]["value"], metres])

    for element in elements.values():
        element["towns"].sort(key=lambda t: (t[2], t[0]))

    print(f"  {len(rows)} towns near them", file=sys.stderr)


def canonical(elements):
    """The snapshot's bytes: each element with its type, id, position and tags, keys sorted, one element a line."""
    lines = []

    for element in elements:
        kept = {"type": element["type"], "id": element["id"], "lat": element["lat"], "lon": element["lon"],
                "tags": element["tags"]}

        if "towns" in element:
            kept["towns"] = element["towns"]
        lines.append(json.dumps(kept, sort_keys=True, ensure_ascii=False, separators=(",", ":")))

    return ("[\n" + ",\n".join(lines) + "\n]\n").encode("utf-8")


def snapshot_source(key, definitions):
    source = definitions.sources.get(key)

    if source is None or not source.collection:
        raise SourceError(f"{key} is not a snapshot in sources.toml")

    return source, next(c for c in definitions.collections if c.name == source.collection)


# Wikidata's properties of a light (sources.toml, wikidata_lights), and those that say an item has ended
WIKIDATA_LIGHT = {"character": "P1030", "height": "P2923", "range": "P2929", "admiralty": "P3562"}
WIKIDATA_ENDED = ("P576", "P582", "P3999")
WIKIDATA_BATCH = 50         # items a request, as many as the API takes
WIKIDATA_PAUSE = 1          # seconds between requests: the API asks to be used slowly, one at a time
WIKIDATA_TRIES = 5


def lighthouse_items(snapshot):
    """
    The Wikidata items of a map snapshot's lighthouses that carry no light of their own, by their wikidata tags,
    sorted: Q38217997 ... Those with a light need none, and asking for them would take the API's time for nothing.
    """
    with open(snapshot, encoding="utf-8") as f:
        elements = json.load(f)

    items = set()

    for element in elements:
        tags = element.get("tags", {})

        if tags.get("man_made") == "lighthouse" and not any(k.startswith("seamark:light") for k in tags):
            items |= {q.strip() for q in tags.get("wikidata", "").split(";") if re.match(r"^Q\d+$", q.strip())}

    return sorted(items, key=lambda q: int(q[1:]))


def wikidata_values(entity, prop):
    """The values of an item's property as text: a string as it is, a quantity's amount without its sign."""
    values = []

    for claim in entity.get("claims", {}).get(prop, []):
        value = claim.get("mainsnak", {}).get("datavalue", {}).get("value")

        if isinstance(value, dict) and "amount" in value:
            value = value["amount"].lstrip("+")

        if isinstance(value, str):
            values.append(value)

    return values


def wikidata_entities(url, items):
    """The items' claims from the API, a batch at a time, slowly; again after a while when it asks for less."""
    entities = {}

    for start in range(0, len(items), WIKIDATA_BATCH):
        query = urllib.parse.urlencode({"action": "wbgetentities", "ids": "|".join(items[start:start + WIKIDATA_BATCH]),
                                        "props": "claims", "format": "json", "maxlag": "5"})
        request = urllib.request.Request(f"{url}?{query}", headers={"User-Agent": SNAPSHOT_AGENT})

        for attempt in range(WIKIDATA_TRIES):
            try:
                with urllib.request.urlopen(request, timeout=120) as response:
                    answer = json.load(response)
            except urllib.error.HTTPError as error:
                if error.code != 429 or attempt == WIKIDATA_TRIES - 1:
                    raise
                time.sleep(WIKIDATA_PAUSE * 10 * (attempt + 1))
                continue

            if "error" in answer and attempt < WIKIDATA_TRIES - 1:
                time.sleep(WIKIDATA_PAUSE * 10 * (attempt + 1))
                continue

            if "error" in answer:
                raise SourceError(f"Wikidata: {answer['error'].get('info', answer['error'])}")

            entities.update(answer.get("entities", {}))
            break

        time.sleep(WIKIDATA_PAUSE)

    return entities


def wikidata_lights(url, items):
    """
    Each item's light, one line each, in the order of the items: its id, the values of the light's properties, and
    whether it has ended. An item without a light characteristic is left out.
    """
    entities = wikidata_entities(url, items)
    lights = []

    for item in items:
        entity = entities.get(item, {})
        light = {"id": item}
        light.update({name: wikidata_values(entity, prop) for name, prop in WIKIDATA_LIGHT.items()})
        light["ended"] = any(entity.get("claims", {}).get(prop) for prop in WIKIDATA_ENDED)

        if light["character"]:
            lights.append(light)

    print(f"  {len(items)} lighthouse items, {len(lights)} with a light characteristic", file=sys.stderr)
    return lights


def canonical_lines(entries):
    """A snapshot's bytes: each entry a line, its keys sorted."""
    lines = [json.dumps(e, sort_keys=True, ensure_ascii=False, separators=(",", ":")) for e in entries]
    return ("[\n" + ",\n".join(lines) + "\n]\n").encode("utf-8")


def take_snapshot(key, definitions=None, map_snapshot=None):
    """
    A fresh snapshot of the source, into the cache under its date; its path. Of the map: named by the date of the
    map. Of Wikidata: the items of map_snapshot's lighthouses, or of the latest map snapshot in the cache, named by
    the day taken.
    """
    definitions = definitions or load()
    source, collection = snapshot_source(key, definitions)

    if source.kind == "wikidata":
        map_snapshot = map_snapshot or snapshot_path(collection.source, definitions, fresh=False)
        date = datetime.date.today().isoformat()
        data = canonical_lines(wikidata_lights(source.url, lighthouse_items(map_snapshot)))
    else:
        date = map_date(source.url)
        data = canonical(snapshot_elements(source.url, collection))
    folder = cache_folder()
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, source.file.format(date=date))

    with open(target + ".part", "wb") as out:
        out.write(data)

    os.replace(target + ".part", target)
    what = f"of the map of {date}" if source.kind == "osm" else f"of {source.kind}, {date}"
    print(f"{key}: a snapshot {what}, {len(data)} bytes, SHA-256 {hashlib.sha256(data).hexdigest()}", file=sys.stderr)
    return target


def cached_snapshots(source):
    """The source's snapshots in the cache, the latest map last."""
    folder = cache_folder()
    pattern = re.compile("^" + re.escape(source.file).replace(re.escape("{date}"), r"\d{4}-\d{2}-\d{2}") + "$")
    names = sorted(n for n in os.listdir(folder) if pattern.match(n)) if os.path.isdir(folder) else []
    return [os.path.join(folder, n) for n in names]


def snapshot_path(key, definitions=None, fresh=True, map_snapshot=None):
    """
    The snapshot to build from: a fresh one, or when its server cannot be reached (or fresh is False), the latest in
    the cache, which is said. A Wikidata snapshot is of map_snapshot's lighthouses. SourceError if there is none at all.
    """
    definitions = definitions or load()
    source, _ = snapshot_source(key, definitions)

    if fresh:
        try:
            return take_snapshot(key, definitions, map_snapshot)
        except (SourceError, OSError, ValueError) as error:
            print(f"{key}: no fresh snapshot ({error}); the latest in the cache is taken", file=sys.stderr)

    cached = cached_snapshots(source)

    if not cached:
        raise SourceError(f"{key}: no snapshot could be taken, and none is in the cache")

    print(f"{key}: the snapshot in the cache, {os.path.basename(cached[-1])}", file=sys.stderr)
    return cached[-1]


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
        if source.collection:
            cached = cached_snapshots(source)
            print(f"{key}: a snapshot, taken afresh at every build; {len(cached)} in the cache"
                  + (f", the latest {os.path.basename(cached[-1])}" if cached else ""))
            continue

        print(f"{key}: {source_path(key, definitions)}")

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except SourceError as error:
        sys.exit(str(error))
