"""
The source cache: each source file of sources.toml downloaded once into a local folder outside every repository, and
used only when its size and SHA-256 are the ones recorded. A file that does not match is never used.

    from navification.fetch import source_path
    kernel = source_path("de440")        # the checked file, downloaded first if it is not in the cache

From the command line:

    python -m navification.fetch                      check every source in the cache, downloading what is missing
    python -m navification.fetch --seed de440 PATH    put a copy you already have into the cache, if it matches

The cache is NAVIFICATION_CACHE if set, else .navification/cache in the home folder. Standard library only.
"""

import hashlib
import os
import shutil
import sys
import tempfile
import urllib.request

from navification.load import load

CHUNK = 1 << 20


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


def main(arguments):
    definitions = load()

    if arguments[:1] == ["--seed"] and len(arguments) == 3:
        print(seed(arguments[1], arguments[2], definitions))
        return 0

    if arguments:
        print(__doc__)
        return 2

    for key in definitions.sources:
        print(f"{key}: {source_path(key, definitions)}")

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except SourceError as error:
        sys.exit(str(error))
