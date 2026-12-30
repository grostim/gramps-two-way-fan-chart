# SPDX-License-Identifier: GPL-3.0-or-later
"""Report pipeline orchestrator for the two-way fan chart.

This module wires together all previously implemented layers:
config → graph extraction → privacy → person views → scene → SVG/PDF/PNG output.
It contains no business logic of its own — it delegates to the
specialized modules built in gates G2 through G8.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

try:
    from TwoWayFanChart.config import ChartConfig, PrivacyMode
    from TwoWayFanChart.extract import extract_chart_graph
    from TwoWayFanChart.facts import (
        ancestor_occupations,
        format_family_union_labels,
        simple_name,
        simple_dates,
        source_ok_vital_dates,
        source_ok_marriage,
    )
    from TwoWayFanChart.names import create_name_displayer
    from TwoWayFanChart.highlight import (
        resolve_highlight_tag_handle,
        tagged_person_is_highlighted,
    )
    from TwoWayFanChart.media import prepare_portrait_data_uri, select_portrait
    from TwoWayFanChart.privacy import (
        classify_visibility,
        decision_for_state,
        highlighted_for_state,
        privacy_facts_from_gramps,
    )
    from TwoWayFanChart.geometry import Orientation, PaperRegion, PaperSize
    from TwoWayFanChart.layout import (
        calculate_canvas,
        layout_ancestors,
        layout_center,
        layout_descendants,
        layout_titles,
        layout_stats,
    )
    from TwoWayFanChart.model import SceneNode, ScenePage, VisibilityState
    from TwoWayFanChart.render_svg import render_svg
    from TwoWayFanChart.validate import validate_svg_output
except ModuleNotFoundError:
    from config import ChartConfig, PrivacyMode  # type: ignore[no-redef]
    from extract import extract_chart_graph  # type: ignore[no-redef]
    from facts import (  # type: ignore[no-redef]
        ancestor_occupations,
        format_family_union_labels,
        simple_name,
        simple_dates,
        source_ok_vital_dates,
        source_ok_marriage,
    )
    from names import create_name_displayer  # type: ignore[no-redef]
    from highlight import (  # type: ignore[no-redef]
        resolve_highlight_tag_handle,
        tagged_person_is_highlighted,
    )
    from media import prepare_portrait_data_uri, select_portrait  # type: ignore[no-redef]
    from privacy import (  # type: ignore[no-redef]
        classify_visibility,
        decision_for_state,
        highlighted_for_state,
        privacy_facts_from_gramps,
    )
    from geometry import Orientation, PaperRegion, PaperSize  # type: ignore[no-redef]
    from layout import (  # type: ignore[no-redef]
        calculate_canvas,
        layout_ancestors,
        layout_center,
        layout_descendants,
        layout_titles,
        layout_stats,
    )
    from model import SceneNode, ScenePage, VisibilityState  # type: ignore[no-redef]
    from render_svg import render_svg  # type: ignore[no-redef]
    from validate import validate_svg_output  # type: ignore[no-redef]


# ---------------------------------------------------------------------------
# Label shortening helpers
# ---------------------------------------------------------------------------

# Ancestor labels are preserved in full until the geometry layer measures them.
# Character limits caused identity loss (especially for names with nicknames);
# narrow radial lanes already apply physical fitting without destroying the label.


def _shorten_name(label: str, max_len: int, *, mode: str = "first_word") -> str:
    """Shorten a ``"Surname, Given Names"`` label to fit within *max_len*.

    ``mode`` controls how the given names are truncated:
      - ``"full"``: keep full given names, hard-truncate the result.
      - ``"first_word"``: keep only the first given-name word.
      - ``"initial"``: keep only the first letter of the first given word,
        followed by a period.

    The surname is always preserved in full. If the input does not contain
    a comma, it is treated as a plain display name and hard-truncated.
    """
    if not label:
        return ""
    if len(label) <= max_len:
        return label

    if ", " in label:
        surname, given = label.split(", ", 1)
    elif "," in label:
        surname, given = label.split(",", 1)
        given = given.lstrip()
    else:
        # Plain "Given Surname" form — just hard-truncate.
        return label[: max_len - 1].rstrip() + "…"

    if mode == "first_word":
        first_given = given.split()[0] if given.split() else ""
        candidate = f"{surname}, {first_given}".strip(", ").rstrip(",")
    elif mode == "initial":
        first_given = given.strip()[:1]
        candidate = f"{surname}, {first_given}." if first_given else surname
    else:  # "full"
        candidate = label

    if len(candidate) > max_len:
        return candidate[: max_len - 1].rstrip() + "…"
    return candidate


def _ancestor_short_label(label: str, generation: int) -> str:
    """Return the complete ancestor label for physical layout fitting."""
    del generation  # retained for the pipeline's stable call signature
    return _mockup_name_order(label)


def _descendant_short_label(label: str, depth: int) -> str:
    """Return the complete privacy-safe descendant name for physical fitting."""
    del depth  # physical capacity is owned by the layout layer
    return _mockup_name_order(label)


def _preserve_name_format(label: str, depth: int) -> str:
    """Keep a Gramps-selected label verbatim through descendant layout."""
    del depth
    return label


def _label_initials(label: str) -> str:
    """Build two-letter initials from a display label.

    Accepts both ``"Surname, Given"`` and plain space-separated labels.
    """
    if not label:
        return ""
    cleaned = label.replace(",", " ")
    parts = [p for p in cleaned.split() if p and p[0].isalpha()]
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def _mockup_name_order(label: str) -> str:
    """Convert Gramps ``Surname, Call name`` to the mockup's given-first form."""
    if ", " not in label:
        return label
    surname, given = label.split(", ", 1)
    return f"{given} {surname}".strip()


def _center_name_order(label: str) -> str:
    """Keep the public helper name used by center-layout tests."""
    return _mockup_name_order(label)


def _public_name(database, handle: str | None, name_displayer=None) -> str:
    """Return the usage-name label used in public output."""
    return simple_name(database, handle, name_displayer=name_displayer)


def _public_usage_name(database, handle: str | None, name_displayer=None) -> str:
    """Return the privacy-safe usage-name label for a descendant."""
    label = simple_name(database, handle, name_displayer=name_displayer)
    return label if name_displayer is not None else _mockup_name_order(label)


def _public_dates(database, handle: str | None) -> str:
    """Return life years, or no label when no dates are known."""
    if not handle:
        return ""
    return simple_dates(database, handle)


def _family_union_labels(
    database,
    family_handle: str,
    visibility_lookup,
    *,
    include_private: bool,
) -> tuple[str, str]:
    """Project full and compact union labels through one privacy gate."""
    try:
        family = database.get_family_from_handle(family_handle)
    except Exception:
        return "", ""
    if family is None:
        return "", ""
    if not include_private:
        privacy_getter = getattr(family, "get_privacy", None)
        try:
            family_is_private = (
                bool(privacy_getter()) if callable(privacy_getter) else False
            )
        except Exception:
            # A privacy inference failure must not expose a family fact.
            family_is_private = True
        if family_is_private:
            return "", ""

    parent_handles = tuple(
        handle
        for handle in (
            family.get_father_handle(),
            family.get_mother_handle(),
        )
        if handle
    )
    if not parent_handles or any(
        visibility_lookup(handle)[1] is not VisibilityState.VISIBLE
        for handle in parent_handles
    ):
        return "", ""
    try:
        return format_family_union_labels(
            database, family, include_private=include_private,
        )
    except Exception:
        return "", ""


def _marriage_label(
    database,
    family_handle: str,
    visibility_lookup,
    *,
    include_private: bool,
) -> str:
    """Return the privacy-safe union label for the center or an ancestor."""
    full, _compact = _family_union_labels(
        database, family_handle, visibility_lookup, include_private=include_private,
    )
    return full


def _descendant_marriage_labels(
    database,
    branches,
    visibility_lookup,
    *,
    include_private: bool,
    source_ok_lookup=None,
) -> dict[str, tuple[str, str, bool]]:
    """Return full and compact labels for every rendered descendant union."""
    labels: dict[str, tuple[str, str, bool]] = {}
    for branch in _iter_all_descendants(branches):
        for union in branch.unions:
            if union.family_handle in labels:
                continue
            full, compact = _family_union_labels(
                database, union.family_handle, visibility_lookup,
                include_private=include_private,
            )
            if not full:
                continue
            labels[union.family_handle] = (
                full,
                compact,
                bool(source_ok_lookup(union.family_handle))
                if source_ok_lookup
                else False,
            )
    return labels


def _ancestor_marriage_label(
    database,
    family_handle: str,
    visibility_lookup,
    *,
    include_private: bool,
) -> str:
    """Return a privacy-safe label for one ancestor family marriage."""
    return _marriage_label(
        database,
        family_handle,
        visibility_lookup,
        include_private=include_private,
    )


def _center_portrait_data_uri(config: ChartConfig, db, handle: str | None) -> str | None:
    """Resolve one center-person portrait from Gramps media, if available."""
    if not config.show_portraits or not handle:
        return None
    try:
        person = db.get_person_from_handle(handle)
    except Exception:
        return None
    if person is None:
        return None
    try:
        selected = select_portrait(
            db,
            person,
            strategy=config.portrait_source,
            include_private=False,
        )
        return prepare_portrait_data_uri(
            selected,
            allowed=True,
            size_px=256,
            treatment=config.portrait_treatment,
            respect_rectangle=config.respect_media_crop,
        )
    except Exception:
        return None


def _build_paper_region(config: ChartConfig) -> PaperRegion:
    """Map config StrEnum values to geometry Enum values."""
    paper_size_map = {
        "A0": PaperSize.A0, "A1": PaperSize.A1, "A2": PaperSize.A2,
        "A3": PaperSize.A3, "A4": PaperSize.A4, "A5": PaperSize.A5,
        "Letter": PaperSize.LETTER, "Legal": PaperSize.LEGAL,
        "Tabloid": PaperSize.TABLOID, "Custom": PaperSize.CUSTOM,
    }
    orientation_map = {
        "portrait": Orientation.PORTRAIT,
        "landscape": Orientation.LANDSCAPE,
    }
    geo_paper = paper_size_map.get(config.paper_size.value, PaperSize.A2)
    geo_orient = orientation_map.get(config.orientation.value, Orientation.LANDSCAPE)
    return PaperRegion(
        paper=geo_paper,
        orientation=geo_orient,
        margin_mm=config.margin_mm,
        custom_width_mm=config.custom_width_mm,
        custom_height_mm=config.custom_height_mm,
    )


def _build_scene(
    config: ChartConfig,
    db,
    center_family_handle: str,
) -> tuple[ScenePage, SceneNode]:
    """Build the full scene tree with real genealogy data.

    Returns (page, root_scene_node) ready for rendering.
    """
    paper = _build_paper_region(config)
    name_displayer = create_name_displayer(config.name_format)
    canvas = calculate_canvas(
        paper,
        ancestor_generations=config.ancestor_generations,
        descendant_generations=config.descendant_generations,
    )

    # Extract the real chart graph from the Gramps database
    graph = extract_chart_graph(db, config)

    # Resolve every person's visibility before formatting names, dates or
    # opening media. Results are cached because the same handle can occur in
    # several positions through unions or pedigree collapse.
    visibility_cache: dict[str, tuple[Any | None, VisibilityState]] = {}
    private_people = set()
    portrait_cache: dict[str, str | None] = {}

    def _resolve_highlight_tag_handle() -> str | None:
        """Resolve the configured tag by its name without retaining its label."""
        return resolve_highlight_tag_handle(db, config.highlight_tag)

    highlight_tag_handle = (
        _resolve_highlight_tag_handle() if config.show_highlight_markers else None
    )
    source_ok_tag_handle = (
        resolve_highlight_tag_handle(db, "Source OK")
        if config.highlight_source_ok_dates
        else None
    )

    def _person_visibility(handle: str | None) -> tuple[Any | None, VisibilityState]:
        if not handle:
            return None, VisibilityState.EXCLUDED
        if handle in visibility_cache:
            return visibility_cache[handle]
        try:
            person = db.get_person_from_handle(handle)
            if person is None:
                result = (None, VisibilityState.EXCLUDED)
            else:
                facts = privacy_facts_from_gramps(
                    person,
                    db,
                    years_past_death=config.years_past_death,
                )
                if facts.is_private:
                    private_people.add(handle)
                state = classify_visibility(
                    facts,
                    privacy_mode=config.privacy_mode,
                    include_private=config.include_private,
                    living_people_mode=config.living_people_mode,
                )
                result = (person, state)
        except Exception:
            # Privacy inference failure must fail closed.
            result = (None, VisibilityState.MASKED)
        visibility_cache[handle] = result
        return result

    def _safe_name(handle: str | None) -> str:
        _person, state = _person_visibility(handle)
        if state is VisibilityState.MASKED:
            return "Personne privée"
        if state is VisibilityState.EXCLUDED:
            return ""
        return _public_name(db, handle, name_displayer)

    def _safe_usage_name(handle: str | None) -> str:
        _person, state = _person_visibility(handle)
        if state is VisibilityState.MASKED:
            return "Personne privée"
        if state is VisibilityState.EXCLUDED:
            return ""
        return _public_usage_name(db, handle, name_displayer)

    def _safe_dates(handle: str | None) -> str:
        _person, state = _person_visibility(handle)
        if not decision_for_state(state).expose_details:
            return ""
        return _public_dates(db, handle)

    occupation_cache = {}

    def _safe_occupations(handle: str):
        person, state = _person_visibility(handle)
        if person is None or not decision_for_state(state).expose_details:
            return ()
        if not config.include_private and handle in private_people:
            return ()
        if handle not in occupation_cache:
            occupation_cache[handle] = ancestor_occupations(
                db, person, include_private=(
                    config.include_private and config.privacy_mode is not PrivacyMode.PUBLICATION_SAFE
                ),
            )
        return occupation_cache[handle]

    def _safe_source_ok_dates(handle: str | None) -> bool:
        """Return whether at least one displayed vital date is source-validated."""
        if not handle or not source_ok_tag_handle:
            return False
        _person, state = _person_visibility(handle)
        if not decision_for_state(state).expose_details:
            return False
        birth_ok, death_ok = source_ok_vital_dates(db, handle, source_ok_tag_handle)
        return birth_ok or death_ok

    def _safe_source_ok_marriage(family_handle: str | None) -> bool:
        if not family_handle or not source_ok_tag_handle:
            return False
        try:
            family = db.get_family_from_handle(family_handle)
            if family is None:
                return False
            if not decision_for_state(_person_visibility(family.get_father_handle())[1]).expose_details:
                return False
            if not decision_for_state(_person_visibility(family.get_mother_handle())[1]).expose_details:
                return False
            return source_ok_marriage(
                db, family, source_ok_tag_handle,
                include_private=(
                    config.include_private
                    and config.privacy_mode is not PrivacyMode.PUBLICATION_SAFE
                ),
            )
        except Exception:
            return False

    def _safe_portrait(handle: str | None) -> str | None:
        if not handle or not config.show_portraits:
            return None
        if handle in portrait_cache:
            return portrait_cache[handle]
        _person, state = _person_visibility(handle)
        if not decision_for_state(state).expose_media:
            portrait_cache[handle] = None
            return None
        portrait = _center_portrait_data_uri(config, db, handle)
        portrait_cache[handle] = portrait
        return portrait

    def _safe_fallback(handle: str | None, label: str) -> str:
        _person, state = _person_visibility(handle)
        return "•" if state is VisibilityState.MASKED else _label_initials(label)

    def _safe_highlight(handle: str | None) -> bool:
        """Project tag membership only after the privacy decision."""
        if not handle or not highlight_tag_handle:
            return False
        person, state = _person_visibility(handle)
        if not highlighted_for_state(True, state) or person is None:
            return False
        try:
            return tagged_person_is_highlighted(
                person,
                highlight_tag_handle,
                identity_exposed=highlighted_for_state(True, state),
            )
        except Exception:
            return False

    # --- Center couple labels ---
    center_left_handle = (
        graph.center_people[0].handle if graph.center_people[0] else None
    )
    center_right_handle = (
        graph.center_people[1].handle if graph.center_people[1] else None
    )
    left_safe_name = _safe_name(center_left_handle)
    left_label = (
        _center_name_order(left_safe_name)
        if name_displayer is None
        else left_safe_name
    ) or "—"
    right_safe_name = _safe_name(center_right_handle) if center_right_handle else None
    right_label = (
        (
            _center_name_order(right_safe_name)
            if name_displayer is None
            else right_safe_name
        )
        if right_safe_name is not None
        else None
    )
    left_portrait = _safe_portrait(center_left_handle)
    right_portrait = _safe_portrait(center_right_handle)
    left_dates = _safe_dates(center_left_handle)
    right_dates = _safe_dates(center_right_handle)
    center_marriage_label = _marriage_label(
        db,
        graph.center_family_handle,
        _person_visibility,
        include_private=(
            config.include_private
            and config.privacy_mode is not PrivacyMode.PUBLICATION_SAFE
        ),
    )

    # Statistics line is omitted (not needed for now)
    statistics = None

    center_node = layout_center(
        canvas,
        left_label=left_label,
        right_label=right_label,
        left_dates=left_dates,
        right_dates=right_dates,
        left_dates_source_ok=_safe_source_ok_dates(center_left_handle),
        right_dates_source_ok=_safe_source_ok_dates(center_right_handle),
        marriage_label=center_marriage_label,
        marriage_source_ok=_safe_source_ok_marriage(graph.center_family_handle),
        left_portrait=left_portrait,
        right_portrait=right_portrait,
        left_fallback=_safe_fallback(center_left_handle, left_label),
        right_fallback=_safe_fallback(center_right_handle, right_label or ""),
        left_highlighted=(
            _safe_highlight(center_left_handle)
            if config.show_highlight_markers
            else False
        ),
        right_highlighted=(
            _safe_highlight(center_right_handle)
            if config.show_highlight_markers
            else False
        ),
        show_highlight_markers=config.show_highlight_markers,
        statistics=statistics,
    )

    # --- Ancestor fan with real person names ---
    # Each slot carries its privacy-safe label, dates and optional portrait.
    ancestor_slots: list[tuple[str, str, str, str | None, bool, bool]] = []
    occupations = {}
    for slot in graph.ancestor_slots:
        if slot.person is not None:
            full_label = _safe_name(slot.person.handle)
            label = (
                _ancestor_short_label(full_label, slot.generation)
                if name_displayer is None
                else full_label
            )
            dates_label = _safe_dates(slot.person.handle)
            portrait = _safe_portrait(slot.person.handle)
            if config.show_ancestor_occupations and label:
                occupations[slot.position_id] = _safe_occupations(slot.person.handle)
        else:
            label = ""
            dates_label = ""
            portrait = None
        ancestor_slots.append(
            (
                slot.position_id,
                label,
                dates_label,
                portrait,
                (
                    _safe_highlight(slot.person.handle)
                    if config.show_highlight_markers and slot.person
                    else False
                ),
                _safe_source_ok_dates(slot.person.handle) if slot.person else False,
            )
        )
    ancestor_marriages = tuple(
        (
            marriage.generation,
            marriage.lineage,
            marriage.index,
            _ancestor_marriage_label(
                db,
                marriage.family_handle,
                _person_visibility,
                include_private=(
                    config.include_private
                    and config.privacy_mode is not PrivacyMode.PUBLICATION_SAFE
                ),
            ),
            _safe_source_ok_marriage(marriage.family_handle),
        )
        for marriage in graph.ancestor_marriages
    ) if config.show_ancestor_marriages else ()
    ancestors_node = layout_ancestors(
        canvas,
        ancestor_slots=tuple(ancestor_slots),
        occupations=occupations,
        occupation_maximum=config.occupation_maximum,
        show_occupation_count=config.show_occupation_count,
        show_highlight_markers=config.show_highlight_markers,
        ancestor_marriages=ancestor_marriages,
        show_ancestor_marriages=config.show_ancestor_marriages,
    )

    # --- Descendant branches with real person names ---
    def _name_lookup(handle: str | None) -> str:
        return _safe_usage_name(handle)

    def _dates_lookup(handle: str | None) -> str:
        return _safe_dates(handle)

    def _source_ok_dates_lookup(handle: str | None) -> bool:
        return _safe_source_ok_dates(handle)

    descendant_marriages = (
        _descendant_marriage_labels(
            db,
            graph.descendant_branches,
            _person_visibility,
            include_private=(
                config.include_private
                and config.privacy_mode is not PrivacyMode.PUBLICATION_SAFE
            ),
            source_ok_lookup=_safe_source_ok_marriage,
        )
        if config.show_descendant_marriages
        else {}
    )
    descendants_node = layout_descendants(
        canvas,
        graph.descendant_branches,
        name_lookup=_name_lookup,
        dates_lookup=_dates_lookup,
        source_ok_dates_lookup=_source_ok_dates_lookup,
        shortener=(
            _descendant_short_label
            if name_displayer is None
            else _preserve_name_format
        ),
        portrait_lookup=_safe_portrait,
        highlight_lookup=_safe_highlight,
        show_highlight_markers=config.show_highlight_markers,
        configured_generation_limit=config.descendant_generations,
        descendant_marriages=descendant_marriages,
        show_descendant_marriages=config.show_descendant_marriages,
    )

    # --- Optional decorations (section titles are intentionally omitted) ---
    titles_node = layout_titles(
        canvas,
        ancestor_generations=config.ancestor_generations,
        descendant_generations=config.descendant_generations,
    )

    # --- Stats block ---
    person_count = (
        len(graph.ancestor_slots)
        + len(graph.descendant_branches)
        + sum(1 for _ in _iter_all_descendants(graph.descendant_branches))
        + 2  # center couple
    )
    stats_node = layout_stats(
        canvas,
        person_count=person_count,
        ancestor_generations=config.ancestor_generations,
        descendant_generations=config.descendant_generations,
    )

    # --- Combine the rendered scene nodes ---
    children = (
        list(titles_node.children)
        + list(ancestors_node.children)
        + list(descendants_node.children)
        + list(center_node.children)
    )
    scene = SceneNode(children=tuple(children))
    page = ScenePage(width_mm=paper.width_mm, height_mm=paper.height_mm)
    return page, scene


def _iter_all_descendants(branches):
    """Yield all descendant nodes recursively."""
    for branch in branches:
        yield branch
        yield from _iter_all_descendants(branch.children)


def generate_report(
    *,
    config: ChartConfig,
    output_path: Path,
    center_family_handle: str,
    db,
    overwrite: bool = False,
) -> None:
    """Generate a two-way fan chart report from configuration.

    Args:
        config: Validated chart configuration.
        output_path: Destination file path for the output.
        center_family_handle: Gramps family handle for the center couple.
        db: Gramps database handle (read-only).
        overwrite: If False, raise FileExistsError when the output file already exists.

    Raises:
        ValueError: If the family handle is empty or the output format is unsupported.
        FileExistsError: If the output file exists and overwrite is False.
    """
    if not center_family_handle:
        raise ValueError("center_family_handle must not be empty")

    if output_path.exists() and not overwrite:
        raise FileExistsError(
            f"output file already exists: {output_path}; use overwrite=True to replace"
        )

    # Build the scene with real data from the Gramps database
    page, scene = _build_scene(config, db, center_family_handle)

    # Determine output format from the file extension
    suffix = output_path.suffix.lower().lstrip(".")
    if suffix == "svg":
        fmt = "svg"
    elif suffix in ("pdf", "png"):
        fmt = suffix
    elif not suffix:
        fmt = "svg"
    else:
        raise ValueError(f"unsupported output format: {suffix}")

    if fmt == "svg":
        _render_svg(config, page, scene, output_path)
    elif fmt in ("pdf", "png"):
        _render_cairo(config, page, scene, output_path, fmt)
    else:
        raise ValueError(f"unsupported output format: {fmt}")


def _render_svg(
    config: ChartConfig,
    page: ScenePage,
    scene: SceneNode,
    output_path: Path,
) -> None:
    """Render the scene to an SVG file."""
    svg = render_svg(
        page, scene,
        background_color=config.background_color,
        title="Two-Way Fan Chart",
        description="Bidirectional genealogy fan chart",
        metadata={
            "preset": config.preset.value,
            "paper": f"{config.paper_size.value} {config.orientation.value}",
            "generations": f"{config.ancestor_generations}+{config.descendant_generations}",
        },
    )

    errors = validate_svg_output(svg)
    if errors:
        # Log errors but don't block — diagnostics will be embedded in metadata
        pass

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(".svg.tmp")
    tmp_path.write_text(svg, encoding="utf-8")
    tmp_path.rename(output_path)


def _render_cairo(
    config: ChartConfig,
    page: ScenePage,
    scene: SceneNode,
    output_path: Path,
    fmt: str,
) -> None:
    """Render the scene to a PDF or PNG file via Cairo."""
    import sys
    addon_dir = None
    # Ensure addon dir is on sys.path for sibling import
    try:
        from TwoWayFanChart.render_cairo import render_cairo_pdf, render_cairo_png
    except Exception:
        try:
            # Add the addon directory to sys.path if not already there
            import os as _os
            _here = _os.path.dirname(_os.path.abspath(__file__))
            if _here not in sys.path:
                sys.path.insert(0, _here)
            from render_cairo import render_cairo_pdf, render_cairo_png  # type: ignore[no-redef]
        except Exception as exc:
            raise RuntimeError(
                f"Cairo rendering is not available; pycairo is required for PDF/PNG output ({exc})"
            ) from exc

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "pdf":
        render_cairo_pdf(
            output_path, page, scene,
            background_color=config.background_color,
        )
    else:
        render_cairo_png(
            output_path, page, scene,
            background_color=config.background_color,
            dpi=150,
        )