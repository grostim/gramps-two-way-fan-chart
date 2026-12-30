# SPDX-License-Identifier: GPL-3.0-or-later
"""Gramps-native options for the Two-Way Fan Chart report."""

from __future__ import annotations

from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.errors import ReportError
from gramps.gen.plug.docgen import (
    FontStyle,
    GraphicsStyle,
    FONT_SANS_SERIF,
    PARA_ALIGN_CENTER,
    PAPER_LANDSCAPE,
    PAPER_PORTRAIT,
    PaperSize as GrampsPaperSize,
    PaperStyle,
    ParagraphStyle,
)
from gramps.gen.plug.menu import (
    BooleanOption,
    ColorOption,
    EnumeratedListOption,
    FamilyOption,
    NumberOption,
)
from gramps.gen.plug.report import MenuReportOptions, stdoptions
from gramps.gen.proxy import LivingProxyDb

try:
    from .config import (
        ChartConfig,
        CURRENT_REPORT_NAME_FORMAT,
        Orientation,
        PaperSize,
        PresetName,
        PrivacyMode,
        build_preset,
    )
except ImportError:
    # Gramps loads add-ons as top-level modules.
    import os, sys
    _dir = os.path.dirname(os.path.abspath(__file__))
    if _dir not in sys.path:
        sys.path.insert(0, _dir)
    from config import (  # type: ignore[no-redef]
        ChartConfig,
        CURRENT_REPORT_NAME_FORMAT,
        Orientation,
        PaperSize,
        PresetName,
        PrivacyMode,
        build_preset,
    )

try:
    _trans = glocale.get_addon_translator(__file__)
except ValueError:
    _trans = glocale.translation
_ = _trans.gettext


CATEGORY_SUBJECT = "Subject and generations"
CATEGORY_FAMILIES = "People and families"
CATEGORY_NAMES = "Names"
CATEGORY_PORTRAITS = "Portraits and medallions"
CATEGORY_PAPER = "Paper and layout"
CATEGORY_COLORS = "Colors and styles"
CATEGORY_PRIVACY = "Privacy"
CURRENT_REPORT_NAME_FORMAT_OPTION_ID = -1


def _enum(label: str, value: str, items: tuple[tuple[str, str], ...]):
    option = EnumeratedListOption(_(label), value)
    for item_value, description in items:
        option.add_item(item_value, _(description))
    return option


class CenterFamilyOption(FamilyOption):
    """Reject explicit family IDs before Gramps enters its report try-block."""

    def __init__(self, label: str, database) -> None:
        super().__init__(label)
        self._database = database

    def set_value(self, value) -> None:
        if value and not self._database.get_family_from_gramps_id(value):
            raise ReportError(
                _("Center family required"),
                _("The selected center family does not exist."),
            )
        super().set_value(value)


class _ExplicitOptionsDict(dict[str, object]):
    """Record option keys explicitly assigned by the CLI/WebAPI parser."""

    def __init__(self, values: dict[str, object]) -> None:
        super().__init__(values)
        self.explicit_keys: set[str] = set()
        self.tracking_enabled = True

    def __setitem__(self, key: str, value: object) -> None:
        super().__setitem__(key, value)
        if self.tracking_enabled:
            self.explicit_keys.add(key)


# Values removed from the option menu must still map to their closest
# supported equivalent so persisted settings from older releases never
# block report generation nor silently change privacy protection.
_LEGACY_VALUE_ALIASES: dict[str, dict[str, str]] = {
    "preset": {"family": "publication"},
    "privacy_mode": {
        "surname_only": "full_name_only",
    },
}


def _normalize_legacy_value(key: str, value: object) -> object:
    """Map a persisted removed option value to its supported equivalent."""
    aliases = _LEGACY_VALUE_ALIASES.get(key)
    if aliases is None or not isinstance(value, str):
        return value
    return aliases.get(value, value)


def _normalize_name_format_value(value: object) -> object:
    """Migrate name-format values persisted by releases before 1.2.94."""
    if value == CURRENT_REPORT_NAME_FORMAT:
        return CURRENT_REPORT_NAME_FORMAT_OPTION_ID
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return value
    return value


class TwoWayFanChartOptions(MenuReportOptions):
    """Expose stable, headless-safe report options through Gramps."""

    def __init__(self, name, dbase) -> None:
        self._database = dbase
        self._applying_preset = False
        super().__init__(name, dbase)
        self.options_dict = _ExplicitOptionsDict(self.options_dict)

    def load_previous_values(self) -> None:
        """Load persisted values and select a real family when none is stored."""
        self._applying_preset = True
        self.options_dict.tracking_enabled = False
        try:
            super().load_previous_values()
            self._apply_default_page_setup()
            self._normalize_loaded_values()
        finally:
            self.options_dict.explicit_keys.clear()
            self.options_dict.tracking_enabled = True
            self._applying_preset = False
        center_option = self.menu.get_option_by_name("center_family")
        family_id = center_option.get_value()
        family = (
            self._database.get_family_from_gramps_id(family_id)
            if family_id
            else None
        )
        if family:
            self.refresh_dependencies()
            return
        try:
            family_handle = next(self._database.iter_family_handles())
        except StopIteration as error:
            raise ReportError(
                _("Center family required"),
                _("The selected family tree contains no family."),
            ) from error
        family = self._database.get_family_from_handle(family_handle)
        if family is None:
            raise ReportError(
                _("Center family required"),
                _("The selected family tree contains no usable family."),
            )
        center_option.set_value(family.get_gramps_id())
        self.refresh_dependencies()

    def _apply_default_page_setup(self) -> None:
        """Use A0 landscape unless this report already has saved page choices."""
        handler = self.handler
        if handler is None:
            return

        saved_page_options = getattr(handler, "saved_option_list", None)
        if saved_page_options is None or not saved_page_options.get_paper_name():
            handler.set_paper_name(PaperSize.A0.value)
        if saved_page_options is None or saved_page_options.get_orientation() is None:
            handler.set_orientation(PAPER_LANDSCAPE)

    def _normalize_loaded_values(self) -> None:
        """Rewrite persisted values that no longer exist to supported ones.

        Older releases stored ``preset=family`` and
        ``privacy_mode=surname_only``. Normalize those aliases to supported
        values so they neither block generation nor weaken privacy. Earlier
        versions also stored the report-default name-format sentinel as a
        string; migrate it to the integer menu ID expected by Gramps' parser.
        """
        for key, aliases in _LEGACY_VALUE_ALIASES.items():
            raw = self.options_dict.get(key)
            if not isinstance(raw, str) or raw not in aliases:
                continue
            mapped = aliases[raw]
            menu_option = self.menu.get_option_by_name(key)
            if menu_option is not None:
                menu_option.set_value(mapped)
            self.options_dict[key] = mapped

        raw_name_format = self.options_dict.get("name_format")
        mapped_name_format = _normalize_name_format_value(raw_name_format)
        if mapped_name_format != raw_name_format:
            menu_option = self.menu.get_option_by_name("name_format")
            if menu_option is not None:
                menu_option.set_value(mapped_name_format)
            self.options_dict["name_format"] = mapped_name_format

    def add_menu_options(self, menu) -> None:
        """Build the supported option categories without GTK widgets."""
        preset = _enum(
            "Preset",
            "publication",
            (
                ("publication", "Publication — mockup"),
                ("compact", "Compact view"),
                ("custom", "Custom"),
            ),
        )
        menu.add_option(_(CATEGORY_SUBJECT), "preset", preset)
        center = CenterFamilyOption(_("Center family"), self._database)
        default_center = ChartConfig().center_family
        if default_center and self._database.get_family_from_gramps_id(default_center):
            center.set_value(default_center)
        menu.add_option(_(CATEGORY_SUBJECT), "center_family", center)
        menu.add_option(
            _(CATEGORY_SUBJECT),
            "ancestor_generations",
            NumberOption(_("Ancestor generations"), 5, 0, 8),
        )
        menu.add_option(
            _(CATEGORY_SUBJECT),
            "descendant_generations",
            NumberOption(_("Descendant generations"), 4, 0, 5),
        )
        menu.add_option(
            _(CATEGORY_FAMILIES),
            "parent_family_policy",
            _enum(
                "Parent family to follow",
                "primary",
                (
                    ("primary", "Primary family"),
                    ("biological", "Prefer biological parents"),
                    ("first", "First available family"),
                ),
            ),
        )
        menu.add_option(
            _(CATEGORY_FAMILIES),
            "descendant_family_policy",
            _enum(
                "Descendant families",
                "all",
                (
                    ("all", "All families"),
                    ("primary", "Primary family only"),
                    ("first", "First family"),
                ),
            ),
        )
        menu.add_option(
            _(CATEGORY_FAMILIES),
            "show_ancestor_marriages",
            BooleanOption(_("Show ancestor marriages"), True),
        )
        menu.add_option(
            _(CATEGORY_FAMILIES),
            "show_descendant_marriages",
            BooleanOption(_("Show descendant marriages"), True),
        )
        menu.add_option(
            _(CATEGORY_FAMILIES),
            "show_ancestor_occupations",
            BooleanOption(_("Show ancestor occupations"), False),
        )
        menu.add_option(
            _(CATEGORY_FAMILIES),
            "occupation_maximum",
            NumberOption(_("Maximum occupations per ancestor"), 2, 1, 3),
        )
        menu.add_option(
            _(CATEGORY_FAMILIES),
            "show_occupation_count",
            BooleanOption(_("Show number of omitted occupations (+N)"), False),
        )
        name_format = stdoptions.add_name_format_option(menu, _(CATEGORY_NAMES))
        format_items = name_format.get_items()
        name_format.set_items(
            [
                (
                    CURRENT_REPORT_NAME_FORMAT_OPTION_ID,
                    _("Current report format"),
                ),
                (0, _("Gramps default")),
                *((number, label) for number, label in format_items if number != 0),
            ]
        )
        # Gramps' CLI/WebAPI parser converts incoming strings to the type of
        # the option's current value. Keep every menu value an integer so a
        # submitted value such as "1" reaches EnumeratedListOption as 1.
        name_format.set_value(CURRENT_REPORT_NAME_FORMAT_OPTION_ID)
        name_format.set_help(_("Choose the name format used in the chart."))
        menu.add_option(
            _(CATEGORY_PORTRAITS),
            "show_portraits",
            BooleanOption(_("Show portraits"), True),
        )
        menu.add_option(
            _(CATEGORY_PORTRAITS),
            "portrait_source",
            _enum(
                "Portrait source",
                "first_image",
                (
                    ("first_image", "First image media"),
                    ("tagged_portrait", "First media marked portrait"),
                    ("primary", "Primary Gramps media"),
                ),
            ),
        )
        menu.add_option(
            _(CATEGORY_PORTRAITS),
            "respect_media_crop",
            BooleanOption(_("Respect MediaRef crop"), True),
        )
        menu.add_option(
            _(CATEGORY_PORTRAITS),
            "portrait_treatment",
            _enum(
                "Portrait treatment",
                "color",
                (("color", "Color"), ("grayscale", "Grayscale"), ("sepia", "Sepia")),
            ),
        )
        menu.add_option(
            _(CATEGORY_PAPER), "margin_mm", NumberOption(_("Uniform margin (mm)"), 12, 0, 100)
        )
        menu.add_option(
            _(CATEGORY_COLORS), "background_color", ColorOption(_("Background color"), "#FAF9F5")
        )
        menu.add_option(
            _(CATEGORY_COLORS),
            "highlight_source_ok_dates",
            BooleanOption(_("Highlight dates tagged Source OK"), False),
        )
        menu.add_option(
            _(CATEGORY_PRIVACY),
            "privacy_mode",
            _enum(
                "Privacy mode",
                "include_all",
                (
                    ("include_all", "Include all"),
                    ("full_name_only", "Full name only"),
                    ("replace_identity", "Replace complete identity"),
                    ("exclude", "Exclude completely"),
                    ("publication_safe", "Safe publication"),
                ),
            ),
        )
        stdoptions.add_private_data_option(menu, _(CATEGORY_PRIVACY), default=True)
        stdoptions.add_living_people_option(
            menu,
            _(CATEGORY_PRIVACY),
            mode=LivingProxyDb.MODE_INCLUDE_ALL,
            after_death_years=0,
        )

        menu.get_option_by_name("show_portraits").connect(
            "value-changed", self.refresh_dependencies
        )
        menu.get_option_by_name("show_ancestor_occupations").connect(
            "value-changed", self.refresh_dependencies
        )
        menu.get_option_by_name("preset").connect(
            "value-changed", self.apply_selected_preset
        )
        for name in self._preset_option_values(ChartConfig()):
            menu.get_option_by_name(name).connect(
                "value-changed", self.mark_configuration_custom
            )
        self.refresh_dependencies()

    @staticmethod
    def _preset_option_values(config: ChartConfig) -> dict[str, object]:
        """Map preset-controlled configuration fields to stable menu keys."""
        return {
            "ancestor_generations": config.ancestor_generations,
            "descendant_generations": config.descendant_generations,
            "parent_family_policy": config.parent_family_policy,
            "descendant_family_policy": config.descendant_family_policy,
            "show_ancestor_marriages": config.show_ancestor_marriages,
            "show_descendant_marriages": config.show_descendant_marriages,
            "show_ancestor_occupations": config.show_ancestor_occupations,
            "occupation_maximum": config.occupation_maximum,
            "show_occupation_count": config.show_occupation_count,
            "show_portraits": config.show_portraits,
            "portrait_source": config.portrait_source,
            "respect_media_crop": config.respect_media_crop,
            "portrait_treatment": config.portrait_treatment,
            "margin_mm": config.margin_mm,
            "background_color": config.background_color,
            "privacy_mode": config.privacy_mode.value,
            "incl_private": config.include_private,
            "living_people": config.living_people_mode,
            "years_past_death": config.years_past_death,
            "highlight_source_ok_dates": config.highlight_source_ok_dates,
        }

    def apply_selected_preset(self) -> None:
        """Atomically apply a named preset while preserving the selected family."""
        if self._applying_preset:
            return
        preset = PresetName(self.menu.get_option_by_name("preset").get_value())
        if preset is PresetName.CUSTOM:
            return
        values = self._preset_option_values(build_preset(preset))
        # Gramps CLI/GrampsWeb applies request options in JSON insertion order.
        # If explicit fields were parsed before ``preset``, the preset callback
        # must not silently erase them. The tracked handler dictionary records
        # exact request keys, including values equal to the persisted baseline.
        handler = getattr(self, "handler", None)
        handler_values = getattr(handler, "options_dict", {}) if handler else {}
        explicit_names = getattr(handler_values, "explicit_keys", set())
        explicit_overrides = {
            name: handler_values[name]
            for name, preset_value in values.items()
            if name in explicit_names
            and handler_values[name] != preset_value
        }
        self._applying_preset = True
        try:
            for name, value in values.items():
                self.menu.get_option_by_name(name).set_value(value)
            for name, value in explicit_overrides.items():
                self.menu.get_option_by_name(name).set_value(value)
            if explicit_overrides:
                preset_option = self.menu.get_option_by_name("preset")
                preset_option.disable_signals()
                try:
                    preset_option.set_value(PresetName.CUSTOM.value)
                finally:
                    preset_option.enable_signals()
                handler_values["preset"] = PresetName.CUSTOM.value
        finally:
            self._applying_preset = False
        self.refresh_dependencies()

    def mark_configuration_custom(self) -> None:
        """Reflect a manual change only when it differs from the active preset."""
        if self._applying_preset:
            return
        preset_option = self.menu.get_option_by_name("preset")
        preset = PresetName(preset_option.get_value())
        if preset is PresetName.CUSTOM:
            return
        expected_values = self._preset_option_values(build_preset(preset))
        if all(
            self.menu.get_option_by_name(name).get_value() == expected
            for name, expected in expected_values.items()
        ):
            return
        self._applying_preset = True
        try:
            preset_option.set_value(PresetName.CUSTOM.value)
            handler = getattr(self, "handler", None)
            handler_values = getattr(handler, "options_dict", None) if handler else None
            if handler_values is not None:
                handler_values["preset"] = PresetName.CUSTOM.value
        finally:
            self._applying_preset = False

    def refresh_dependencies(self) -> None:
        """Coordinate pure option availability without depending on GTK widgets."""
        menu = self.menu
        portraits_enabled = bool(
            menu.get_option_by_name("show_portraits").get_value()
        )
        for name in (
            "portrait_source",
            "respect_media_crop",
            "portrait_treatment",
        ):
            menu.get_option_by_name(name).set_available(portraits_enabled)
        occupations_enabled = bool(
            menu.get_option_by_name("show_ancestor_occupations").get_value()
        )
        for name in ("occupation_maximum", "show_occupation_count"):
            menu.get_option_by_name(name).set_available(occupations_enabled)

    def _gramps_page_setup(
        self,
    ) -> tuple[PaperSize, Orientation, float | None, float | None]:
        """Read the standard Gramps page size/orientation selected for the report."""
        handler = self.handler
        defaults = ChartConfig()
        default_page_setup = (
            defaults.paper_size,
            defaults.orientation,
            defaults.custom_width_mm,
            defaults.custom_height_mm,
        )
        if handler is None:
            return default_page_setup

        handler_options = getattr(handler, "options_dict", {})
        try:
            raw_orientation = handler_options.get("papero")
            if raw_orientation is None:
                raw_orientation = handler.get_orientation()
        except AttributeError:
            return default_page_setup
        if isinstance(raw_orientation, str):
            lowered = raw_orientation.lower()
            if lowered == "portrait":
                native_orientation = PAPER_PORTRAIT
            elif lowered == "landscape":
                native_orientation = PAPER_LANDSCAPE
            else:
                try:
                    native_orientation = int(raw_orientation)
                except ValueError as error:
                    raise ValueError("invalid Gramps page orientation") from error
        else:
            try:
                native_orientation = int(raw_orientation)
            except (TypeError, ValueError) as error:
                raise ValueError("invalid Gramps page orientation") from error

        if native_orientation == PAPER_PORTRAIT:
            orientation = Orientation.PORTRAIT
        elif native_orientation == PAPER_LANDSCAPE:
            orientation = Orientation.LANDSCAPE
        else:
            raise ValueError("invalid Gramps page orientation")

        try:
            native_paper = handler.get_paper()
        except AttributeError:
            native_paper = None
        raw_paper_name = handler_options.get("papers")
        if raw_paper_name is None:
            try:
                raw_paper_name = (
                    native_paper.get_name()
                    if native_paper is not None
                    else handler.get_paper_name()
                )
            except AttributeError:
                return default_page_setup
        if not isinstance(raw_paper_name, str):
            raise ValueError("invalid Gramps page size")

        if raw_paper_name in ("Custom", "Custom Size"):
            paper_size = PaperSize.CUSTOM
        else:
            try:
                paper_size = PaperSize(raw_paper_name)
            except ValueError:
                paper_size = PaperSize.CUSTOM

        if paper_size is not PaperSize.CUSTOM:
            return paper_size, orientation, None, None

        if (
            native_paper is not None
            and native_paper.get_name() == raw_paper_name
            and native_paper.get_width() > 0
            and native_paper.get_height() > 0
        ):
            paper_for_layout = native_paper
        else:
            custom_size_cm = handler.get_custom_paper_size()
            if (
                not isinstance(custom_size_cm, (list, tuple))
                or len(custom_size_cm) != 2
            ):
                raise ValueError("Gramps custom page size requires two dimensions")
            paper_for_layout = GrampsPaperSize(
                raw_paper_name,
                float(custom_size_cm[0]),
                float(custom_size_cm[1]),
            )

        page_size = PaperStyle(paper_for_layout, native_orientation).get_size()
        custom_width_mm = float(page_size.get_width()) * 10
        custom_height_mm = float(page_size.get_height()) * 10
        if custom_width_mm <= 0 or custom_height_mm <= 0:
            raise ValueError("Gramps page size must have positive dimensions")
        return paper_size, orientation, custom_width_mm, custom_height_mm

    def build_chart_config(self) -> ChartConfig:
        """Project the complete Gramps menu into one validated value object."""
        menu = self.menu

        def value(name: str):
            return menu.get_option_by_name(name).get_value()

        def normalized(name: str):
            """Menu value with removed legacy enum members mapped forward.

            The menu already rejected a stale persisted member on load, so
            consult ``options_dict`` only when it contains a known legacy
            alias. A valid but older saved value must not override a value
            the user has since selected in the menu.
            """
            raw = value(name)
            mapped = _normalize_legacy_value(name, raw)
            if mapped == raw:
                stored = self.options_dict.get(name, raw)
                stored_mapped = _normalize_legacy_value(name, stored)
                if stored_mapped != stored:
                    mapped = stored_mapped
            return mapped

        center_family = value("center_family")
        if not center_family or not self._database.get_family_from_gramps_id(
            center_family
        ):
            raise ReportError(
                _("Center family required"),
                _("Select an existing family before generating the chart."),
            )

        name_format = value("name_format")
        if name_format == CURRENT_REPORT_NAME_FORMAT_OPTION_ID:
            name_format = CURRENT_REPORT_NAME_FORMAT
        try:
            paper_size, orientation, custom_width, custom_height = (
                self._gramps_page_setup()
            )
            return ChartConfig(
                center_family=center_family,
                preset=PresetName(normalized("preset")),
                ancestor_generations=value("ancestor_generations"),
                descendant_generations=value("descendant_generations"),
                parent_family_policy=value("parent_family_policy"),
                descendant_family_policy=value("descendant_family_policy"),
                show_ancestor_marriages=value("show_ancestor_marriages"),
                show_descendant_marriages=value("show_descendant_marriages"),
                show_ancestor_occupations=value("show_ancestor_occupations"),
                occupation_maximum=value("occupation_maximum"),
                show_occupation_count=value("show_occupation_count"),
                show_portraits=value("show_portraits"),
                portrait_source=value("portrait_source"),
                respect_media_crop=value("respect_media_crop"),
                portrait_treatment=value("portrait_treatment"),
                paper_size=paper_size,
                orientation=orientation,
                margin_mm=value("margin_mm"),
                custom_width_mm=custom_width,
                custom_height_mm=custom_height,
                background_color=value("background_color"),
                privacy_mode=PrivacyMode(normalized("privacy_mode")),
                include_private=value("incl_private"),
                living_people_mode=value("living_people"),
                years_past_death=value("years_past_death"),
                highlight_tag="",
                show_highlight_markers=False,
                highlight_source_ok_dates=value("highlight_source_ok_dates"),
                name_format=name_format,
            )
        except (TypeError, ValueError) as error:
            raise ReportError(
                _("Invalid chart options"),
                str(error),
            ) from error

    def get_subject(self) -> str:
        return _("Two-Way Fan Chart")

    def make_default_style(self, default_style):
        """Make the default output style for the Two-Way Fan Chart report."""
        # Paragraph Styles
        f_style = FontStyle()
        f_style.set_size(18)
        f_style.set_bold(1)
        f_style.set_type_face(FONT_SANS_SERIF)
        p_style = ParagraphStyle()
        p_style.set_font(f_style)
        p_style.set_alignment(PARA_ALIGN_CENTER)
        p_style.set_description(_("The style used for the title."))
        default_style.add_paragraph_style("TWFC-Title", p_style)

        f_style = FontStyle()
        f_style.set_size(9)
        f_style.set_type_face(FONT_SANS_SERIF)
        p_style = ParagraphStyle()
        p_style.set_font(f_style)
        p_style.set_alignment(PARA_ALIGN_CENTER)
        p_style.set_description(_("The basic style used for the text display."))
        default_style.add_paragraph_style("TWFC-Text", p_style)

        f_style = FontStyle()
        f_style.set_size(7)
        f_style.set_type_face(FONT_SANS_SERIF)
        p_style = ParagraphStyle()
        p_style.set_font(f_style)
        p_style.set_alignment(PARA_ALIGN_CENTER)
        p_style.set_description(_("The style used for generation labels."))
        default_style.add_paragraph_style("TWFC-GenLabel", p_style)

        # Graphics Styles
        g_style = GraphicsStyle()
        g_style.set_paragraph_style("TWFC-Title")
        default_style.add_draw_style("TWFC-Graphic-title", g_style)

        g_style = GraphicsStyle()
        g_style.set_paragraph_style("TWFC-Text")
        default_style.add_draw_style("TWFC-Graphic-text", g_style)

        g_style = GraphicsStyle()
        g_style.set_paragraph_style("TWFC-GenLabel")
        default_style.add_draw_style("TWFC-Graphic-genlabel", g_style)
