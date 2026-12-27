"""
The loader against the real definitions, and against broken copies of them: every rule must refuse what it is there
to refuse. Run from the repository root: python -m unittest
"""

import os
import shutil
import tempfile
import unittest

from navification.load import ROOT, DefinitionError, load, mark_text


class RealDefinitions(unittest.TestCase):

    def setUp(self):
        self.definitions = load()

    def test_sizes_as_on_the_device(self):
        # The sizes NaviPuter's record classes have used since before the definitions: header and record, checksum
        # included
        sizes = {name: (f.header.size, f.record.size) for name, f in self.definitions.formats.items()}
        self.assertEqual(sizes, {
            "star_catalogue": (4, 19),
            "star_positions": (9, 20),
            "solar_catalogue": (4, 20),
            "solar_ephemeris": (9, 101),
            "waypoints": (25, 143),      # 111 before the description, 2026-12-17
            "routes": (25, 70),
            "observation_plan": (82, 23),
            "jupiter_eclipses": (11, 15),
            "index": (11, 24),           # 171 before the compact layout, 2026-12-24
            "background_waypoints": (25, 143),
            "background_index": (11, 24),
            "background_location_index": (11, 171),
            "background_location_lists": (11, 11),
            "lunar_plan": (81, 24),
            "time_log": (17, 89),        # the result log's header, ArchiveHeader
            "magnetic_model": (42, 38),
            "compass_log": (17, 73),
        })

    def test_same_layout(self):
        # A collection's files have the layouts of the waypoints and the index, under file types of their own
        formats = self.definitions.formats
        self.assertEqual(formats["background_waypoints"].layout_of, "waypoints")
        self.assertIs(formats["background_waypoints"].record, formats["waypoints"].record)
        self.assertEqual(formats["background_index"].file_type.id, 36)
        self.assertEqual(formats["background_location_index"].record.field("next").dimensions, (39,))
        self.assertIs(formats["background_index"].record, formats["index"].record)

    def test_coefficients_are_three_axes_of_eight(self):
        coefficient = self.definitions.formats["solar_ephemeris"].record.field("coefficient")
        self.assertEqual((coefficient.offset, coefficient.dimensions, coefficient.size), (3, (3, 8), 96))

    def test_index_bounds(self):
        # The key fields after the first stay below their bound, so a record has one place only
        bounds = {name: [(b.field, [o.name for o in b.below]) for b in f.index.bounds]
                  for name, f in self.definitions.formats.items()}
        self.assertEqual(bounds, {
            "star_catalogue": [],
            "star_positions": [("year_index", ["num_years"])],
            "solar_catalogue": [],
            "solar_ephemeris": [("day_offset", ["num_days"])],
            "waypoints": [],
            "routes": [],
            "observation_plan": [],
            "jupiter_eclipses": [],
            "index": [],
            "background_waypoints": [],
            "background_index": [],
            "background_location_index": [],
            "background_location_lists": [],
            "lunar_plan": [],
            "time_log": [],
            "magnetic_model": [],
            "compass_log": [],
        })

    def test_header_copies(self):
        self.assertEqual({s.name: s.header_copies for s in self.definitions.data_sets}, {"flash": 1, "sd": 0})

    def test_placement(self):
        sets = {s.name: s for s in self.definitions.data_sets}
        self.assertEqual({n: (s.medium, s.built_from) for n, s in sets.items()},
                         {"flash": ("flash", "sd"), "sd": ("card", "")})
        spans = {t.name: t.span for t in self.definitions.file_types if t.storage == "master"}
        self.assertEqual(spans, {"SOLAR_EPHEMERIS": "planets", "STAR_CATALOGUE": "", "STAR_POSITIONS": "stars",
                                 "SOLAR_CATALOGUE": "", "JUPITER_ECLIPSES": "planets",
                                 "MAGNETIC_MODEL": ""})
        # The flash set has the card's stars, not its planets
        self.assertTrue(sets["flash"].same_span(sets["sd"], "stars"))
        self.assertFalse(sets["flash"].same_span(sets["sd"], "planets"))

    def test_checks(self):
        self.assertEqual((self.definitions.checks.series_accuracy, self.definitions.checks.star_smoothness), (1e-7, 0.3))

    def test_registry(self):
        ids = {t.name: t.id for t in self.definitions.file_types}
        self.assertEqual(ids["STAR_CATALOGUE"], 2)
        self.assertEqual(ids["INDEX"], 101)
        self.assertEqual(ids["SYSTEM"], 18)
        self.assertEqual(ids["OBSERVATIONS"], 21)
        self.assertEqual([r.id for r in self.definitions.retired], [10, 11, 12, 13, 14, 15, 16, 17, 20, 28, 100])
        self.assertEqual(ids["PERSISTENCE"], 30)
        self.assertEqual(ids["WAYPOINTS"], 29)
        storage = {t.name: t.storage for t in self.definitions.file_types}
        self.assertEqual(storage["RESULTS"], "history")
        self.assertEqual(storage["OBSERVATIONS"], "low_loss")
        self.assertEqual(storage["SOLAR_EPHEMERIS"], "master")
        self.assertEqual(storage["WAYPOINTS"], "high_loss")
        self.assertEqual((storage["BACKGROUND_WAYPOINTS"], storage["BACKGROUND_INDEX"]), ("background", "background"))
        self.assertEqual(self.definitions.file_type("BACKGROUND_WAYPOINTS").file, "")

    def test_decisions(self):
        self.assertEqual(len(self.definitions.stars), 59)
        self.assertEqual(self.definitions.stars[-1].name, "Albireo")
        self.assertEqual([b.name for b in self.definitions.bodies if b.used],
                         ["Sun", "Venus", "Moon", "Mars", "Jupiter", "Saturn"])

    def test_asterisms(self):
        orion = next(a for a in self.definitions.asterisms if a.name == "Orion")
        mintaka = next(s for s in orion.stars if s.name == "Mintaka")
        self.assertEqual(len(self.definitions.asterisms), 36)
        # The model's zero degrees taken with the sign it means: -0 deg 17' 57"
        self.assertAlmostEqual(mintaka.dec, -0.299095, places=6)
        self.assertEqual(orion.lines[0], (0, 1))

    def test_eclipses(self):
        eclipses = self.definitions.eclipses
        self.assertEqual([(m.number, m.name, m.target) for m in eclipses.moons],
                         [(1, "Io", 501), (2, "Europa", 502), (3, "Ganymede", 503), (4, "Callisto", 504)])
        self.assertEqual(self.definitions.formats["jupiter_eclipses"].constants,
                         {"moon_bits": 15, "reappears_bit": 16})

    def test_magnetic(self):
        magnetic = self.definitions.magnetic
        self.assertEqual((magnetic.source, magnetic.reference_radius, magnetic.valid_years), ("wmm2025", 6371.2, 5.0))
        self.assertLess(magnetic.blackout_h, magnetic.caution_h)
        self.assertEqual(self.definitions.file_type("MAGNETIC_MODEL").storage, "master")

    def test_reading(self):
        reading = {r.folder: r for r in self.definitions.reading}
        self.assertEqual(set(reading), {"licenses", "licenses/firmware"})
        self.assertEqual(reading["licenses"].made_by, "pipeline")
        self.assertIn("<collection>.csv", reading["licenses"].files)
        self.assertEqual(reading["licenses/firmware"].made_by, "build")

    def test_collections(self):
        lights = next(c for c in self.definitions.collections if c.name == "lights")
        self.assertEqual((lights.file, lights.index, lights.sets, lights.structures),
                         ("lights.bin", "lights.idx", ("sd",), True))
        self.assertEqual(lights.area, ())
        self.assertTrue(lights.contains(-54.8, -68.3))
        self.assertIn("Faro", lights.name_words)
        self.assertIn("de", lights.filler_words)
        self.assertIn("Cabo", lights.place_words)
        self.assertIn("name:en", lights.index_names)
        self.assertNotIn("name:pl", lights.index_names)
        source = self.definitions.sources[lights.source]
        self.assertEqual((source.collection, source.size, source.sha256), ("lights", 0, ""))
        # The navigational lights are seen near, not looked up by name; the harbours named as their towns
        aids = next(c for c in self.definitions.collections if c.name == "aids")
        harbours = next(c for c in self.definitions.collections if c.name == "harbours")
        self.assertEqual(aids.index, "")
        self.assertEqual((harbours.town_kinds, harbours.merge_within), (("city", "town", "village"), 3000))
        self.assertEqual(harbours.unindexed_kinds, ("Anchorage",))
        # Each marked by the user's own icon
        self.assertEqual((lights.mark, aids.mark, harbours.mark), ("lighthouse", "light", "anchor"))
        self.assertEqual(mark_text(harbours.mark), "")
        self.assertEqual(mark_text("*"), "*")
        self.assertIn(("W card", "cardinal-W"), aids.description_icons)
        # Listed from the widest zoom each one's use needs: the lighthouses at every length
        self.assertEqual((lights.listed_from, aids.listed_from, harbours.listed_from), (1, 7, 2))
        self.assertIn((-55.5, -131.0), harbours.far_points)
        lights_source = self.definitions.sources[lights.light_source]
        self.assertEqual((lights_source.kind, lights_source.collection), ("wikidata", "lights"))

    def test_lighthouse_items_without_a_light(self):
        # The Wikidata items asked for: of lighthouses that carry no light of their own, a list of them split
        import json
        from navification.fetch import lighthouse_items
        elements = [
            {"tags": {"man_made": "lighthouse", "wikidata": "Q38217997"}},
            {"tags": {"man_made": "lighthouse", "wikidata": "Q5; Q12"}},
            {"tags": {"man_made": "lighthouse", "wikidata": "Q7", "seamark:light:character": "Fl"}},
            {"tags": {"seamark:type": "light_major", "wikidata": "Q9"}},
            {"tags": {"man_made": "lighthouse", "wikidata": "not an item"}},
        ]

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "map.json")

            with open(path, "w", encoding="utf-8") as f:
                json.dump(elements, f)

            self.assertEqual(lighthouse_items(path), ["Q5", "Q12", "Q38217997"])

    def test_area_contains(self):
        from navification.load import Collection
        square = Collection("square", "square.bin", "square.idx", "", ("sd",), ((0, 0), (0, 10), (10, 10), (10, 0)),
                            (), True, 150)
        self.assertTrue(square.contains(5, 5))
        self.assertFalse(square.contains(5, 15))
        self.assertTrue(square.meets(8, 8, 12, 12))
        self.assertFalse(square.meets(20, 20, 30, 30))


class BrokenDefinitions(unittest.TestCase):
    """A copy of the definitions with one thing broken: loading it must fail, naming the problem."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.root = os.path.join(self.folder, "definitions")
        shutil.copytree(ROOT, self.root, ignore=shutil.ignore_patterns(".git", "__pycache__", "tests"))

    def tearDown(self):
        shutil.rmtree(self.folder)

    def replace(self, relative, old, new):
        path = os.path.join(self.root, relative)

        with open(path, encoding="utf-8") as f:
            text = f.read()

        self.assertIn(old, text, f"the test's text is not in {relative}")

        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new, 1))

    def assert_refused(self, words):
        with self.assertRaises(DefinitionError) as caught:
            load(self.root)

        self.assertTrue(any(words in p for p in caught.exception.problems),
                        f"no problem mentions {words!r}: {caught.exception.problems}")

    def test_id_zero(self):
        self.replace("file_types.toml", "id = 1\n", "id = 0\n")
        self.assert_refused("0 is never assigned")

    def test_retired_id_reused(self):
        self.replace("file_types.toml", "id = 101\n", "id = 100\n")
        self.assert_refused("given twice")

    def test_retired_id_with_a_name(self):
        self.replace("file_types.toml", 'id = 14\nretired', 'id = 14\nname = "AGAIN"\nretired')
        self.assert_refused("can never be assigned again")

    def test_unknown_storage(self):
        self.replace("file_types.toml", 'storage = "low_loss"\n', 'storage = "precious"\n')
        self.assert_refused("not one of")

    def test_reading_folder_climbing_out(self):
        self.replace("file_types.toml", 'folder = "licenses/firmware"', 'folder = "../licenses"')
        self.assert_refused("climbs out")

    def test_reading_made_by_nobody(self):
        self.replace("file_types.toml", 'made_by = "build"', 'made_by = "hand"')
        self.assert_refused("not one of ('pipeline', 'build')")

    def test_device_file_kept_as_a_master(self):
        self.replace("file_types.toml", 'storage = "disposable"\n', 'storage = "master"\n')
        self.assert_refused("the pipeline's files are masters or background")

    def test_pipeline_file_without_format(self):
        self.replace("file_types.toml", 'format = "star_catalogue"\n', "")
        self.assert_refused("names no format")

    def test_key_field_left_out_of_the_index(self):
        self.replace("formats/star_positions.toml", "star_index * header.num_years + year_index",
                     "star_index * header.num_years")
        self.assert_refused("key field year_index is not used")

    def test_index_from_a_field_that_is_not_a_key(self):
        self.replace("formats/star_positions.toml", "star_index * header.num_years + year_index",
                     "star_index * header.num_years + year_index + distance")
        self.assert_refused("not an unsigned integer")

    def test_index_terms_that_overlap(self):
        # The step of year_index is not within that of star_index: two records could share a place
        self.replace("formats/star_positions.toml", "star_index * header.num_years + year_index",
                     "star_index + year_index * header.num_years")
        self.assert_refused("does not divide")

    def test_index_term_without_a_key(self):
        self.replace("formats/star_positions.toml", "star_index * header.num_years + year_index",
                     "star_index * header.num_years + year_index + 1")
        self.assert_refused("exactly one key field")

    def test_medium_unknown(self):
        self.replace("decisions/generation.toml", 'medium = "card"', 'medium = "tape"')
        self.assert_refused("medium 'tape' is not one of")

    def test_built_from_the_same_medium(self):
        self.replace("decisions/generation.toml", 'medium = "flash"', 'medium = "card"')
        self.assert_refused("is built from 'sd'")

    def test_built_from_no_set(self):
        self.replace("decisions/generation.toml", 'built_from = "sd"', 'built_from = "tape"')
        self.assert_refused("is built from 'tape'")

    def test_span_of_a_catalogue_is_refused_unknown(self):
        self.replace("file_types.toml", 'span = "stars"', 'span = "moons"')
        self.assert_refused("follows the span 'moons'")

    def test_too_many_header_copies(self):
        self.replace("decisions/generation.toml", "header_copies = 1 ", "header_copies = 10 ")
        self.assert_refused("header_copies 10 is not 0 to 9")

    def test_check_without_a_value(self):
        self.replace("decisions/generation.toml", "series_accuracy = 1e-7", "series_accuracy = 0.0")
        self.assert_refused("checks.series_accuracy")

    def test_record_without_key(self):
        self.replace("formats/star_catalogue.toml", ', key = true', '')
        self.assert_refused("no key field")

    def test_header_without_file_type_first(self):
        self.replace("formats/star_catalogue.toml", '{ name = "file_type", type = "u8" },\n', "")
        self.assert_refused("does not start with file_type")

    def test_unknown_type(self):
        self.replace("formats/star_positions.toml", '{ name = "x", type = "f32" }', '{ name = "x", type = "f16" }')
        self.assert_refused("is unknown")

    def test_star_name_too_long(self):
        self.replace("decisions/stars.toml", 'name = "Albireo"', 'name = "Albireo the Beautiful"')
        self.assert_refused("longer than 16")

    def test_star_twice(self):
        self.replace("decisions/stars.toml", 'name = "Albireo"', 'name = "Vega"')
        self.assert_refused("Vega is given twice")

    def test_body_numbers_with_a_gap(self):
        self.replace("decisions/bodies.toml", "number = 7\n", "number = 8\n")
        self.assert_refused("do not run 0, 1, 2")

    def add_stars(self, count):
        with open(os.path.join(self.root, "decisions", "stars.toml"), "a", encoding="utf-8") as f:
            f.writelines(f'\n[[star]]\nname = "Extra {n}"\nhip = {100000 + n}\n' for n in range(count))

    def test_127_stars_fit_the_body_numbers(self):
        self.add_stars(127 - len(load(self.root).stars))
        self.assertEqual(len(load(self.root).stars), 127)

    def test_128_stars_do_not(self):
        self.add_stars(128 - len(load(self.root).stars))
        self.assert_refused("at most 127")

    def test_asterism_line_to_no_star(self):
        self.replace("decisions/asterisms.toml", '["Betelgeuse", "Bellatrix"]', '["Betelgeuse", "Bellatrixx"]')
        self.assert_refused("does not join two of its stars")

    def test_asterism_star_twice(self):
        self.replace("decisions/asterisms.toml", 'name = "Bellatrix", ra', 'name = "Betelgeuse", ra')
        self.assert_refused("given twice")

    def test_asterism_star_not_a_direction(self):
        self.replace("decisions/asterisms.toml", "dec = 7.407064", "dec = 97.407064")
        self.assert_refused("is not a direction")

    def test_eclipse_light_all(self):
        self.replace("decisions/eclipses.toml", "light = 0.05", "light = 1.5")
        self.assert_refused("is not a part of the moon's light")

    def test_eclipse_limit_left_out(self):
        self.replace("decisions/eclipses.toml", "limb_least = 10.0\n", "")
        self.assert_refused("limb_least None is not a positive number")

    def test_eclipse_map_edges_out_of_order(self):
        self.replace("decisions/eclipses.toml", "[4.0, 8.0, 15.0]", "[4.0, 15.0, 8.0]")
        self.assert_refused("are not three distances")

    def test_eclipse_moons_out_of_order(self):
        self.replace("decisions/eclipses.toml", "number = 2", "number = 5")
        self.assert_refused("the moons' numbers do not run")

    def test_eclipse_kernel_unknown(self):
        self.replace("decisions/eclipses.toml", 'kernel = "jup365"', 'kernel = "jup999"')
        self.assert_refused("is not a source")

    def test_magnetic_source_unknown(self):
        self.replace("decisions/magnetic.toml", 'source = "wmm2025"', 'source = "wmm1990"')
        self.assert_refused("is not a source")

    def test_magnetic_zones_reversed(self):
        self.replace("decisions/magnetic.toml", "caution_h = 6000.0", "caution_h = 1000.0")
        self.assert_refused("is not below caution_h")

    def test_magnetic_radius_left_out(self):
        self.replace("decisions/magnetic.toml", "reference_radius = 6371.2\n", "")
        self.assert_refused("reference_radius None is not a positive number")

    def test_unknown_model(self):
        self.replace("decisions/stars.toml", 'model = "alpha_centauri"', 'model = "beta_centauri"')
        self.assert_refused("no model 'beta_centauri'")

    def test_collection_in_no_set(self):
        self.replace("decisions/collections.toml", 'sets = ["sd"]', 'sets = ["card"]')
        self.assert_refused("are not data sets of generation.toml")

    def test_collection_with_a_data_file_name(self):
        self.replace("decisions/collections.toml", 'file = "lights.bin"', 'file = "solar.bin"')
        self.assert_refused("is not a short .bin name of its own")

    def test_collection_index_with_the_body_index_name(self):
        self.replace("decisions/collections.toml", 'index = "lights.idx"', 'index = "body.idx"')
        self.assert_refused("is not a short .idx name of its own")

    def test_towns_too_far(self):
        self.replace("decisions/collections.toml", "towns_within = 10000", "towns_within = 50000")
        self.assert_refused("towns_within is not 1 to 20000 metres")

    def test_merge_too_far(self):
        self.replace("decisions/collections.toml", "merge_within = 3000", "merge_within = 30000")
        self.assert_refused("merge_within 30000 is not 0 to 10000 metres")

    def test_collection_without_its_snapshot(self):
        self.replace("decisions/collections.toml", 'source = "osm_lights"', 'source = "de440"')
        self.assert_refused("is not a snapshot of the map for it")

    def test_light_source_of_the_map(self):
        self.replace("decisions/collections.toml", 'light_source = "wikidata_lights"', 'light_source = "osm_lights"')
        self.assert_refused("is not a Wikidata snapshot for it")

    def test_snapshot_of_an_unknown_kind(self):
        self.replace("sources.toml", 'kind = "wikidata"', 'kind = "gossip"')
        self.assert_refused("is not one of")

    def test_map_snapshot_of_wikidata(self):
        self.replace("decisions/collections.toml", 'source = "osm_lights"', 'source = "wikidata_lights"')
        self.assert_refused("is not a snapshot of the map for it")

    def test_snapshot_of_no_collection(self):
        self.replace("sources.toml", 'collection = "lights"', 'collection = "pizzerias"')
        self.assert_refused("is a snapshot for no collection")

    def test_snapshot_with_a_hash(self):
        self.replace("sources.toml", 'collection = "lights"', 'collection = "lights"\nsize = 5')
        self.assert_refused("is a snapshot, taken afresh")

    def test_shown_name_not_indexed(self):
        self.replace("decisions/collections.toml", 'shown_name = ["seamark:name",', 'shown_name = ["name:pl", "seamark:name",')
        self.assert_refused("not among the index_names")

    def test_place_word_of_two(self):
        self.replace("decisions/collections.toml", '"Cabo", "Cap",', '"Cabo de", "Cap",')
        self.assert_refused("place_words are not single words")

    def test_collection_in_the_flash(self):
        self.replace("decisions/collections.toml", 'sets = ["sd"]', 'sets = ["sd", "flash"]')
        self.assert_refused("background information is never in the flash")

    def test_collection_area_of_two_corners(self):
        self.replace("decisions/collections.toml", "same_place = 150", "same_place = 150\narea = [[35.0, 1.0], [36.0, 2.0]]")
        self.assert_refused("the area is not three or more")

    def test_two_collections_of_one_label(self):
        # Several collections may be, each its own files and label (NaviPuter keeps the health of each file)
        path = os.path.join(self.root, "decisions", "collections.toml")

        with open(path, encoding="utf-8") as f:
            text = f.read()

        second = text[text.index("[[collection]]"):].replace('"lights"', '"more"').replace("lights.", "more.")
        second = second.replace('"osm_lights"', '"osm_more"')

        with open(path, "w", encoding="utf-8") as f:
            f.write(text + "\n" + second)

        with open(os.path.join(self.root, "sources.toml"), "a", encoding="utf-8") as f:
            f.write('\n[osm_more]\nfile = "osm-more-{date}.json"\nurl = "https://qlever.dev/api/osm-planet"\n'
                    'collection = "more"\n')

        self.assert_refused("label Light is given twice")

    def test_background_type_with_a_file(self):
        self.replace("file_types.toml", 'name = "BACKGROUND_INDEX"', 'name = "BACKGROUND_INDEX"\nfile = "x.idx"')
        self.assert_refused("a background file takes its name from its collection")

    def test_background_made_by_the_device(self):
        self.replace("file_types.toml", 'name = "BACKGROUND_INDEX"\nmade_by = "pipeline"',
                     'name = "BACKGROUND_INDEX"\nmade_by = "device"')
        self.assert_refused("the pipeline's files are masters or background")

    def test_same_layout_of_nothing(self):
        self.replace("formats/background_index.toml", 'same_layout_as = "index"', 'same_layout_as = "nothing"')
        self.assert_refused("is not a format with a layout of its own")

    def test_mark_of_no_icon(self):
        self.replace("decisions/collections.toml", 'mark = "lighthouse"', 'mark = "tower"')
        self.assert_refused("mark 'tower' is neither")

    def test_description_icon_of_no_icon(self):
        self.replace("decisions/collections.toml", '["N card", "cardinal-N"]', '["N card", "north"]')
        self.assert_refused("description_icons ['N card', 'north']")

    def test_listed_from_beyond_the_hash(self):
        self.replace("decisions/collections.toml", "listed_from = 7", "listed_from = 17")
        self.assert_refused("listed_from 17 is not a length of the hash")

    def test_mark_of_a_letter(self):
        self.replace("decisions/collections.toml", 'mark = "lighthouse"', 'mark = "L"')
        self.assert_refused("mark 'L' is neither")

    def test_collection_taking_nothing(self):
        self.replace("decisions/collections.toml",
                     'seamark_types = ["lighthouse", "light_major", "light_vessel", "light_float"]', "seamark_types = []")
        self.replace("decisions/collections.toml", "structures = true", "structures = false")
        self.assert_refused("takes nothing")

    def test_no_copies(self):
        self.replace("decisions/generation.toml", "copies = 3\n", "copies = 0\n")
        self.assert_refused("copies 0 is not 1 to 9")

    def test_copies_left_out(self):
        self.replace("decisions/generation.toml", "copies = 3\n", "")
        self.assert_refused("copies 0 is not 1 to 9")

    def test_too_many_years_of_stars(self):
        self.replace("decisions/generation.toml", "years = 100", "years = 300")
        self.assert_refused("do not fit the year count")


if __name__ == "__main__":
    unittest.main()
