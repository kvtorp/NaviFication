# NaviFication

The single source of truth for the files and decisions shared by
[NaviPuter](https://github.com/kvtorp/NaviPuter), a celestial navigation computer, and the NaviMeris pipeline that
makes its data files. NaviFication is navi + specification, in the family of NaviPuter (navi + computer).

Nothing here runs on the device. It is what both projects agree on, written down once:

| Path | What |
|---|---|
| `file_types.toml` | the registry of file type ids, the first byte of every file header: every file, shared or device-only, and the retired ids that can never be reused |
| `formats/` | the layout of each shared file: header and record fields, key fields, and the index rule that places a record in its file |
| `decisions/` | what the files hold: the solar system bodies and their numbers, the stars and their order, the data sets and their spans, what counts as an eclipse of Jupiter's moons, the magnetic model, and how far their data may stray (the checks) |
| `sources.toml` | the source data (the JPL kernels, Hipparcos) by URL, size and SHA-256 |
| `navification/load.py` | the one reading of all of the above, with offsets, sizes and every rule checked |
| `navification/fetch.py` | the source cache: downloads each source once, and uses it only if its hash matches |
| `navification/models/` | the astronomy models a decision can name, such as the orbit of alpha Centauri A and the World Magnetic Model: used by the pipeline for the card files, and by NaviPuter for its test references, so the two agree |

Each project generates its own code from the loader's output: NaviPuter its C++ record classes, the pipeline its
Python writers and readers. A field that is removed or renamed here breaks the build of the code that uses it, in both
projects, so they cannot drift apart.

## Use

Both projects carry NaviFication as a git submodule. Clone them with it:

    git clone --recurse-submodules https://github.com/kvtorp/NaviPuter.git

or, in a clone made without it:

    git submodule update --init

The loader needs nothing but Python 3.11 or later:

    python -m navification.load        # loads and checks everything, and prints a summary
    python -m unittest                 # the rules, against the definitions and against broken copies of them
    python -m navification.fetch       # fills the source cache
    python -m navification.models.alpha_centauri    # the model of alpha Centauri A, against measured positions

## The rules

- File type ids are 1 to 255. 0 is never assigned, so a blank header never passes as a known file. A layout that
  changes takes a new id; the old one is retired, with its reason, and never assigned again.
- Every header starts with its file type, one byte. Every header and record ends with a two-byte UBX checksum, which
  is implied, not declared.
- Every record carries its own position: its key fields, with the header's fields, give its index in the file. The
  checksum then covers its position too, so a sound record in the wrong place is caught.
- The index rule is a sum of products with one key field in each, the slowest first, like the digits of a number:
  `body_index * header.num_days + day_offset`. Each key field after the first has a bound, the step of the term before
  it divided by its own (`day_offset < num_days`), which the loader works out and the readers check. Without it, body
  1, day 400 would pass for body 2, day 35 in a file of 365 days.
- Everything is little-endian. Offsets are computed, never written by hand.

## Types

| Type | Bytes |
|---|---|
| `u8` `u16` `u24` `u32`, `i8` `i16` `i32` | 1 2 3 4, 1 2 4 |
| `f32` `f64` | 4 8 |
| `ascii[n]` | n, NUL-padded |
| `T[a]`, `T[a][b]` | arrays; a size is a number or a constant of the format |

## Licence

MIT, in `LICENSE`: the definitions and the code alike.

Written with Claude, Anthropic's AI model. The author set the direction, the decisions and the principles, and
reviewed the work; much of the code was written by Claude.
