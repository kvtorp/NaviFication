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

A snapshot (a source with a collection) is OpenStreetMap as the Overpass API gave it on the day: it cannot be downloaded
again, as the map changes. --snapshot asks Overpass for the collection's places in the tiles of the bounding box of its
area that the area reaches into, tile by tile, and writes them as canonical JSON, every element sorted, so that the
same map gives the same bytes. If they are the bytes recorded, the snapshot goes into the cache; if not, it is kept
beside them under the day's name, and the lines to record it in sources.toml are printed. The map is OpenStreetMap's,
under the ODbL: see sources.toml.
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

# A snapshot's tiles: degrees on a side, the time Overpass is given for each, and the tries before giving up
SNAPSHOT_TILE = 3
SNAPSHOT_TIMEOUT = 180
SNAPSHOT_TRIES = 8
SNAPSHOT_AGENT = "NaviFication/1 (open data for a navigation instrument)"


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


def overpass_query(collection, south, west, north, east):
    """The Overpass query for a collection's places within a box: its seamark types, and its structures if taken."""
    box = f"{south:.6g},{west:.6g},{north:.6g},{east:.6g}"
    # One exact match per kind: a regular expression makes Overpass look at every value of the key
    parts = [f'nwr["seamark:type"="{kind}"]({box});' for kind in collection.seamark_types]

    if collection.structures:
        parts.append(f'nwr["man_made"="lighthouse"]({box});')

    return f"[out:json][timeout:{SNAPSHOT_TIMEOUT}];({''.join(parts)});out tags center;"


def overpass(url, query):
    """Overpass's answer to a query, tried again while the server is busy."""
    request = urllib.request.Request(url, data=urllib.parse.urlencode({"data": query}).encode(),
                                     headers={"User-Agent": SNAPSHOT_AGENT})

    for attempt in range(SNAPSHOT_TRIES):
        try:
            with urllib.request.urlopen(request, timeout=SNAPSHOT_TIMEOUT + 60) as response:
                return json.load(response)
        except (OSError, ValueError) as error:
            print(f"  Overpass busy ({error}), again in {30 * (attempt + 1)} s", file=sys.stderr)
            time.sleep(30 * (attempt + 1))

    raise SourceError("Overpass did not answer")


def snapshot_elements(url, collection):
    """Every element of the collection's kinds in the bounding box of its area, tile by tile, each once."""
    latitudes = [c[0] for c in collection.area]
    longitudes = [c[1] for c in collection.area]
    south, north, west, east = min(latitudes), max(latitudes), min(longitudes), max(longitudes)
    elements = {}
    tile_south = south

    while tile_south < north:
        tile_west = west

        while tile_west < east:
            tile = (tile_south, tile_west, min(tile_south + SNAPSHOT_TILE, north), min(tile_west + SNAPSHOT_TILE, east))
            tile_west += SNAPSHOT_TILE

            # Only the tiles the area reaches into: the rest of the box is desert and mountains
            if not collection.meets(*tile):
                continue

            answer = overpass(url, overpass_query(collection, *tile))

            for element in answer.get("elements", []):
                elements[(element["type"], element["id"])] = element

            print(f"  {tuple(round(v, 6) for v in tile)}: {len(answer.get('elements', []))}", file=sys.stderr)

        tile_south += SNAPSHOT_TILE

    return [elements[k] for k in sorted(elements)]


def canonical(elements):
    """The snapshot's bytes: each element with its type, id, position and tags, keys sorted, one element a line."""
    lines = []

    for element in elements:
        centre = element.get("center", {})
        kept = {"type": element["type"], "id": element["id"], "lat": element.get("lat", centre.get("lat")),
                "lon": element.get("lon", centre.get("lon")), "tags": element.get("tags", {})}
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
        print(f"{key}: a new snapshot. To use it, record in sources.toml:\n"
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
