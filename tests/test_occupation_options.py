import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gramps.cli.plug import _convert_str_to_match_type
from gramps.gen.errors import ReportError
from gramps.gen.plug.menu import BooleanOption, NumberOption
from gramps.gen.plug.report import _options as gramps_report_options

from TwoWayFanChart.config import ChartConfig, PresetName, build_preset
from TwoWayFanChart.options import TwoWayFanChartOptions


DEFAULTS = {
    "show_ancestor_occupations": False,
    "occupation_maximum": 2,
    "show_occupation_count": False,
}


class FakeDatabase:
    db_name = "occupation-test-tree"

    def get_family_from_gramps_id(self, gramps_id):
        return object() if gramps_id == "F0055" else None


class OccupationOptionTests(unittest.TestCase):
    def setUp(self):
        self.options = TwoWayFanChartOptions("occupation-test", FakeDatabase())
        self.option = self.options.menu.get_option_by_name

    def test_menu_and_config_contract(self):
        config = self.options.build_chart_config()
        for key, default in DEFAULTS.items():
            with self.subTest(key=key):
                option_type = (
                    NumberOption if key == "occupation_maximum" else BooleanOption
                )
                self.assertIsInstance(self.option(key), option_type)
                self.assertEqual(self.options.options_dict[key], default)
                self.assertEqual(self.option(key).get_value(), default)
                self.assertEqual(getattr(config, key), default)
        maximum = self.option("occupation_maximum")
        self.assertEqual(
            (maximum.get_min(), maximum.get_max(), maximum.get_step()), (1, 3, 1)
        )

    def test_dependencies_and_custom_values_round_trip(self):
        show = self.option("show_ancestor_occupations")
        maximum = self.option("occupation_maximum")
        count = self.option("show_occupation_count")
        self.assertFalse(maximum.get_available())
        self.assertFalse(count.get_available())
        show.set_value(True)
        self.assertEqual(self.options.build_chart_config().preset, PresetName.CUSTOM)
        self.assertTrue(maximum.get_available())
        self.assertTrue(count.get_available())
        count.set_value(True)
        for limit in (1, 2, 3):
            with self.subTest(limit=limit):
                maximum.set_value(limit)
                config = self.options.build_chart_config()
                self.assertTrue(config.show_ancestor_occupations)
                self.assertEqual(config.occupation_maximum, limit)
                self.assertTrue(config.show_occupation_count)
        show.set_value(False)
        self.assertFalse(maximum.get_available())
        self.assertFalse(count.get_available())
        self.assertFalse(self.options.build_chart_config().show_ancestor_occupations)
        show.set_value(True)
        self.assertEqual(maximum.get_value(), 3)
        self.assertTrue(count.get_value())

    def test_named_presets_restore_all_occupation_defaults(self):
        for preset in (PresetName.COMPACT, PresetName.PUBLICATION):
            with self.subTest(preset=preset):
                expected = build_preset(preset)
                self.option("show_ancestor_occupations").set_value(True)
                self.option("occupation_maximum").set_value(1)
                self.option("show_occupation_count").set_value(True)
                self.option("preset").set_value(preset.value)
                config = self.options.build_chart_config()
                self.assertEqual(config.preset, preset)
                for key, default in DEFAULTS.items():
                    self.assertEqual(getattr(expected, key), default)
                    self.assertEqual(getattr(config, key), default)
                self.assertFalse(self.option("occupation_maximum").get_available())
                self.assertFalse(self.option("show_occupation_count").get_available())

    def test_explicit_overrides_survive_a_later_cli_preset(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            gramps_report_options,
            "REPORT_OPTIONS",
            str(Path(directory) / "options.xml"),
        ):
            self.options.load_previous_values()
            for key, raw in (
                ("show_ancestor_occupations", "True"),
                ("occupation_maximum", "3"),
                ("show_occupation_count", "True"),
                ("preset", "compact"),
            ):
                value = _convert_str_to_match_type(raw, self.options.options_dict[key])
                self.options.options_dict[key] = value
                self.option(key).set_value(value)
            config = self.options.build_chart_config()
            self.assertEqual(config.preset, PresetName.CUSTOM)
            self.assertEqual(config.ancestor_generations, 2)
            self.assertTrue(config.show_ancestor_occupations)
            self.assertEqual(config.occupation_maximum, 3)
            self.assertTrue(config.show_occupation_count)

    def test_invalid_maximum_is_rejected_by_config_and_report(self):
        for invalid in (0, 4, True, 1.5, "2"):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(ValueError, "occupation_maximum"):
                    ChartConfig(occupation_maximum=invalid)
                self.option("occupation_maximum").set_value(invalid)
                with self.assertRaises(ReportError):
                    self.options.build_chart_config()

    def test_occupation_switches_require_booleans(self):
        for key in ("show_ancestor_occupations", "show_occupation_count"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                ChartConfig(**{key: "false"})

    def test_both_references_document_defaults_limits_and_count(self):
        addon = Path(__file__).parents[1] / "TwoWayFanChart"
        for filename in ("OPTIONS.md", "OPTIONS.fr.md"):
            text = (addon / filename).read_text(encoding="utf-8")
            for key, default in DEFAULTS.items():
                with self.subTest(filename=filename, key=key):
                    section = text.partition(f"### {key}\n")[2].split("\n##", 1)[0]
                    self.assertIn(f"`{str(default).lower()}`", section)
                    if key == "occupation_maximum":
                        self.assertIn("1–3", section)
                    if key == "show_occupation_count":
                        self.assertIn("+N", section)


if __name__ == "__main__":
    unittest.main()
