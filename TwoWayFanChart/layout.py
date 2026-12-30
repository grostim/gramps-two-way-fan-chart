# SPDX-License-Identifier: GPL-3.0-or-later
"""Page canvas layout calculations for the two-way fan chart."""

from __future__ import annotations

import math
from dataclasses import dataclass

try:
    from TwoWayFanChart.geometry import PaperRegion, polar_to_cartesian, deg2rad
    from TwoWayFanChart.model import (
        DescendantBranch,
        Occupation,
        SceneCircle,
        SceneImage,
        SceneMarker,
        SceneLegend,
        SceneNode,
        SceneRect,
        SceneSector,
        SceneText,
        ScenePathText,
        estimate_emblem_text_width,
        estimate_text_width,
        split_marriage_emblem,
    )
    from TwoWayFanChart.styles import (
        ancestor_fill,
        descendant_generation_fill,
        MEDALLION_BORDER,
        MEDALLION_FILL,
        HIDDEN_FILL,
        TEXT_DARK,
        TEXT_GREY,
        SOURCE_OK_DATE_FILL,
        CONTINUATION_DOT_FILL,
        SECTOR_STROKE,
        SECTOR_STROKE_WIDTH,
    )
except ModuleNotFoundError:
    from geometry import PaperRegion, polar_to_cartesian, deg2rad  # type: ignore[no-redef]
    from model import (  # type: ignore[no-redef]
        DescendantBranch,
        Occupation,
        SceneCircle,
        SceneImage,
        SceneMarker,
        SceneLegend,
        SceneNode,
        SceneRect,
        SceneSector,
        SceneText,
        ScenePathText,
        estimate_emblem_text_width,
        estimate_text_width,
        split_marriage_emblem,
    )
    from styles import (  # type: ignore[no-redef]
        ancestor_fill,
        descendant_generation_fill,
        MEDALLION_BORDER,
        MEDALLION_FILL,
        HIDDEN_FILL,
        TEXT_DARK,
        TEXT_GREY,
        SOURCE_OK_DATE_FILL,
        CONTINUATION_DOT_FILL,
        SECTOR_STROKE,
        SECTOR_STROKE_WIDTH,
    )


# ---------------------------------------------------------------------------
# Layout constants (mm) — defaults from spec §5.6
# ---------------------------------------------------------------------------

_TITLE_ZONE_MM = 14.0  # retained for ChartCanvas compatibility
_LEGEND_ZONE_MM = 18.0  # legend at bottom
_STATS_ZONE_MM = 6.0  # statistics line
_MIN_CENTER_RADIUS_MM = 8.0  # minimum medallion radius
_RING_GAP_MM = 0.3  # white space between generation rings
_DESCENDANT_FIRST_GEN_LINE_GAP_MM = 4.0  # minimum readable baseline gap
# When the target grandchild ring is widened, keep enough radial room in later
# rings for their identity labels before asking the direct-child ring to donate
# any remaining space. The value scales down on smaller paper sizes.
_DESCENDANT_LATER_RING_MIN_WIDTH_MM = 30.0
# The descendant fan fills the same publication radius as the ancestor fan,
# so both halves share one geometric contract and one visual weight. Keep the
# ratio explicit so the A0 maquette and its regression probes stay in sync.
_DESCENDANT_OUTER_RADIUS_RATIO = 1.0
# Issue #77 (revised): explicit radial multipliers for the descendant
# generation rings. After visualizing the fully uniform profile, the direct
# child ring is compact (×0.8), the great-grandchild ring dominates (×1.2),
# and the remaining rings stay neutral (×1). `_descendant_ring_ratios`
# normalizes by total weight, so the displayed profile follows the leading
# prefix of the table.
_DESCENDANT_RING_RATIOS = (0.8, 1, 1.2, 1, 1)
_DESCENDANT_MEDALLION_TARGET_RATIO = 28 / 600
_MEDALLION_EDGE_CLEARANCE_MM = 1.6
_MEDALLION_TEXT_RESERVE_RATIO = 0.58
_DIRECT_LABEL_MIN_FONT_SIZE_MM = 2.0
_DATE_FONT_STEP_MM = 1.0
_MIN_DATE_FONT_SIZE_MM = 0.25
_MIN_NAME_FONT_SIZE_MM = _MIN_DATE_FONT_SIZE_MM + _DATE_FONT_STEP_MM
# Issue #85: readable floor for a descendant name. A couple cell whose two rails
# cannot both fit used to shrink the names until whole generations rendered
# below a millimetre (unreadable at any print size). Names never go below this;
# the renderer's horizontal compression absorbs the remaining overflow, exactly
# as it does for the direct-generation labels that already share this floor.
_DESCENDANT_NAME_FLOOR_MM = _DIRECT_LABEL_MIN_FONT_SIZE_MM
# Layout font sizes are expressed in millimetres; one typographic point is
# 25.4 / 72 mm. Descendant dates use this smaller step without changing the
# established ancestor date sizing above.
_DESCENDANT_DATE_FONT_STEP_MM = 25.4 / 72.0
_MIN_DESCENDANT_NAME_FONT_SIZE_MM = (
    _MIN_DATE_FONT_SIZE_MM + _DESCENDANT_DATE_FONT_STEP_MM
)
# Absolute name-size ceiling per descendant crown (mm). Crown 3 used to sit at
# 3.6 mm, which the fully grown #71/#77 fan no longer justifies: on A0 its
# radial lane is ~65 mm while the longest label only needs ~8.7 mm, so the
# constant — not the geometry — decided the rendered size. The ladder is
# raised while staying monotonic and below the ancestor caps
# ({1: 7.0, 2: 6.0, 3: 5.0, 4: 4.2, 5: 3.5}) so both fans keep one visual
# weight. Narrow paper still degrades through the measured lane capacity.
_DESCENDANT_NAME_TARGETS_MM = {2: 5.4, 3: 4.9, 4: 4.4, 5: 4.0}
_DESCENDANT_DENSE_FIRST_GEN_TARGET_MM = 5.4
_DESCENDANT_DENSE_FIRST_GEN_MIN_FONT_MM = 3.2


def _descendant_name_target(depth: int) -> float:
    """Return the nominal name size for a descendant crown."""
    return _DESCENDANT_NAME_TARGETS_MM.get(
        depth, _DESCENDANT_NAME_TARGETS_MM[5]
    )


# Issue #83: a descendant couple always keeps two parallel radial rails, and a
# narrower sector reduces the rail size rather than merging both identities onto
# one line. Issue #85: the tangent offset of each rail is derived from the font's
# real glyph box — the layout's font renders a 1.3625 em box (measured on a size
# sweep in Chromium, constant from 20 to 160 px), so a pair separated by only
# 2 * 0.68 = 1.36 em put the two rails' ink in contact at EVERY size. The 0.68
# was calibrated to "just touch", which reads as overlapping text.
_COUPLE_GLYPH_BOX_EM = 1.3625
_COUPLE_RAIL_GAP_EM = 0.30
_COUPLE_RAIL_OFFSET_EM = (_COUPLE_GLYPH_BOX_EM + _COUPLE_RAIL_GAP_EM) / 2.0
# Issue #85: the arc a couple consumes across its cell. Two rails sit
# `2 * _COUPLE_RAIL_OFFSET_EM` apart (centre to centre), and each text line is
# `_COUPLE_GLYPH_BOX_EM` tall, so the pair needs both measurements -- not just
# the separation. Sizing a couple on the separation alone let a cell be narrower
# than the text it had to hold, which is what made a name bite into the
# neighbouring rail line.
_COUPLE_TANGENTIAL_EM = 2.0 * _COUPLE_RAIL_OFFSET_EM + _COUPLE_GLYPH_BOX_EM
# The tangential budget a couple needs, in em of the rail size, is
# `_COUPLE_TANGENTIAL_EM` above (separation + glyph box). `max_width` is NOT this
# budget: a rail's `max_width` bounds its RADIAL text length, because the label
# runs from the centre outwards. Setting `max_width` to the cell's arc instead
# made Cairo squash labels to 7.5% of their width in the exported PDF.


@dataclass(frozen=True, slots=True)
class ChartCanvas:
    """Pre-calculated page regions for a two-way fan chart."""

    page_width_mm: float
    page_height_mm: float
    content_width_mm: float
    content_height_mm: float
    title_zone_mm: float
    legend_zone_mm: float
    center_radius_mm: float
    ancestor_inner_radius_mm: float
    ancestor_outer_radius_mm: float
    descendant_inner_radius_mm: float
    descendant_outer_radius_mm: float
    center_cx_mm: float
    center_cy_mm: float


def calculate_canvas(
    paper: PaperRegion,
    *,
    ancestor_generations: int,
    descendant_generations: int,
) -> ChartCanvas:
    """Calculate all page regions from paper size, margins, and generation counts.

    The layout fills the page: the center medallion occupies ~18% of the
    available radius, and both the ancestor and descendant halves extend to
    the same outer radius.
    """
    content_w = paper.content_width_mm
    content_h = paper.content_height_mm

    title_zone = _TITLE_ZONE_MM
    legend_zone = _LEGEND_ZONE_MM + _STATS_ZONE_MM

    # Legend, stats card and family summary are intentionally omitted from the
    # publication scene. Keep their dimensions in ChartCanvas for API
    # compatibility, but do not reserve blank page bands for absent content.
    available_h = content_h
    available_w = content_w

    # Fill almost the complete content height while keeping the fan inside the
    # printable area.
    max_radius = min(available_h / 2, available_w / 2) * 0.94

    # Center zone: the mockup uses 190 px inside a 600 px fan radius.
    # The ancestor/descendant rings start at this radius.
    center_radius = max(_MIN_CENTER_RADIUS_MM, max_radius * (190.0 / 600.0))

    # Both halves share the full publication radius: the ancestor fan above
    # and the descendant fan below stay anchored on the same center ring.
    ancestor_outer = max_radius if ancestor_generations > 0 else center_radius
    descendant_outer = (
        max_radius * _DESCENDANT_OUTER_RADIUS_RATIO
        if descendant_generations > 0
        else center_radius
    )

    cx = paper.effective_margin_left_mm + content_w / 2

    # Center the visible composition bounds instead of the rosace itself, so
    # the page margins stay balanced when the two halves differ in extent.
    top_extent = ancestor_outer
    bottom_extent = descendant_outer
    cy = paper.effective_margin_top_mm + (
        content_h + top_extent - bottom_extent
    ) / 2

    return ChartCanvas(
        page_width_mm=paper.width_mm,
        page_height_mm=paper.height_mm,
        content_width_mm=content_w,
        content_height_mm=content_h,
        title_zone_mm=title_zone,
        legend_zone_mm=legend_zone,
        center_radius_mm=center_radius,
        ancestor_inner_radius_mm=center_radius,
        ancestor_outer_radius_mm=ancestor_outer,
        descendant_inner_radius_mm=center_radius,
        descendant_outer_radius_mm=descendant_outer,
        center_cx_mm=cx,
        center_cy_mm=cy,
    )


# ---------------------------------------------------------------------------
# Polar coordinate helpers (using the geometry module convention)
# ---------------------------------------------------------------------------

def _polar(cx: float, cy: float, r: float, angle_deg: float) -> tuple[float, float]:
    """Convert polar to cartesian. Angle 0=up, positive=clockwise (SVG convention)."""
    return polar_to_cartesian(r, deg2rad(angle_deg), cx, cy)


def _arc_text_path(
    cx: float, cy: float, r: float,
    start_angle: float, end_angle: float,
    *,
    lower: bool = False,
) -> str:
    """Build an SVG arc path suitable for textPath text placement.

    For upper-half sectors (ancestors), text reads left-to-right along the arc.
    For lower-half sectors (descendants), text is flipped to remain upright.
    """
    # Add a small margin so text doesn't touch sector boundaries
    margin = min(2.0, max(0.3, (end_angle - start_angle) * 0.06))
    a0 = start_angle + margin
    a1 = end_angle - margin
    if a1 <= a0:
        a0, a1 = start_angle, end_angle

    if lower:
        # For lower half, draw arc right-to-left so text is upright
        x1, y1 = _polar(cx, cy, r, a1)
        x2, y2 = _polar(cx, cy, r, a0)
        large = 1 if abs(a1 - a0) > 180 else 0
        return f"M {x1:.4f} {y1:.4f} A {r:.4f} {r:.4f} 0 {large} 0 {x2:.4f} {y2:.4f}"
    else:
        # For upper half, draw arc left-to-right
        x1, y1 = _polar(cx, cy, r, a0)
        x2, y2 = _polar(cx, cy, r, a1)
        large = 1 if abs(a1 - a0) > 180 else 0
        return f"M {x1:.4f} {y1:.4f} A {r:.4f} {r:.4f} 0 {large} 1 {x2:.4f} {y2:.4f}"


# ---------------------------------------------------------------------------
# Position ID parsing (extract.py uses "ancestor-{lineage}-{gen}-{index}")
# ---------------------------------------------------------------------------

def _parse_position_id(pid: str) -> tuple[str, int] | None:
    """Parse a position_id like 'ancestor-a-1-0' into (lineage, generation)."""
    if not pid:
        return None
    parts = pid.split("-")
    if len(parts) >= 4 and parts[0] == "ancestor":
        lineage = parts[1]
        try:
            gen = int(parts[2])
            return (lineage, gen)
        except ValueError:
            pass
    return None


def _extract_initials(label: str) -> str:
    """Extract initials from a display name like 'Doe, Jane' -> 'DJ'."""
    if not label:
        return ""
    if label in {"Personne privée", "Personnes privées"}:
        return "•"
    parts = label.replace(",", " ").split()
    parts = [p for p in parts if p and p[0].isalpha()]
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0][:2].upper()
    # Use first letter of first name + first letter of last name
    return (parts[0][0] + parts[-1][0]).upper()


def _outward_radial_rotation(deg: float) -> float:
    """Rotate a horizontal baseline onto the sector's radial axis.

    Chart angles use 0° at the top while SVG text starts horizontally. The
    -90° correction aligns the baseline with the center-to-sector vector; the
    optional half-turn then keeps labels upright on the left side.
    """
    rot = deg - 90.0
    normalized = rot % 360
    if 90 < normalized < 270:
        rot += 180
    return rot


def _upright_tangent_rotation(deg: float) -> float:
    """Rotate a tangent label while keeping its baseline readable."""
    rot = deg
    normalized = rot % 360
    if 90 < normalized < 270:
        rot += 180
    return rot


def _tangent_offset(
    x: float,
    y: float,
    angle_deg: float,
    offset: float,
) -> tuple[float, float]:
    """Move a polar point along its local clockwise tangent."""
    angle = math.radians(angle_deg)
    return x + math.cos(angle) * offset, y + math.sin(angle) * offset


def _couple_line_offsets(
    angle_deg: float,
    separation: float,
) -> tuple[float, float]:
    """Return tangent offsets with the individual on the upper visual line."""
    # The SVG y component of the tangent changes sign on the lower fan's
    # vertical axis. Reverse the offsets on the left half so the spouse line
    # does not move above the individual there.
    if math.sin(math.radians(angle_deg)) < 0.0:
        return separation, -separation
    return -separation, separation


def _ancestor_radial_name_lane(
    *,
    medallion_position: float,
    medallion_radius: float,
    outer_radius: float,
) -> tuple[float, float]:
    """Return the center and width of the radial name lane in one cell.

    Generation-three names are turned 90° from the ring tangent. Their text
    width therefore consumes the radial space after the medallion, not the
    angular arc length used by curved labels in the nearer rings.
    """
    text_start = medallion_position + medallion_radius + 2.0
    text_end = outer_radius - 1.5
    width = max(0.0, text_end - text_start)
    return text_start + width / 2.0, width


def _ancestor_tangent_name_lane(
    *,
    name_radius: float,
    sweep_angle: float,
) -> tuple[float, float]:
    """Return the center and chord width of a tangent name lane."""
    half_chord = name_radius * math.sin(
        math.radians(max(sweep_angle, 0.0) / 2.0)
    )
    return name_radius, max(0.0, 2.0 * half_chord - 2.0)


def _ancestor_arc_text_capacity(
    *,
    text_radius: float,
    sweep_angle: float,
) -> float:
    """Return the usable arc length for one curved ancestor label."""
    margin = min(2.0, max(0.3, max(sweep_angle, 0.0) * 0.06))
    usable_sweep = max(0.0, sweep_angle - 2.0 * margin)
    return max(0.0, text_radius * math.radians(usable_sweep))


def _date_font_size(name_font_size: float) -> float:
    """Return the date size, exactly one scene unit below the name size."""
    if name_font_size < _MIN_NAME_FONT_SIZE_MM:
        # A date below the minimum readable date size is omitted by the
        # callers rather than forcing the generation's complete name below
        # its measured capacity or violating the one-step relationship.
        return 0.0
    return name_font_size - _DATE_FONT_STEP_MM


def _descendant_date_font_size(name_font_size: float) -> float:
    """Return a descendant date size one typographic point below its name."""
    if name_font_size < _MIN_DESCENDANT_NAME_FONT_SIZE_MM:
        return 0.0
    return name_font_size - _DESCENDANT_DATE_FONT_STEP_MM


def _font_size_for_width(
    content: str,
    *,
    target_size: float,
    max_width: float,
    minimum_size: float | None = None,
) -> float:
    """Return the largest size that keeps complete content in its lane.

    A leading marriage emblem is measured at its scaled size so the
    enlarged symbol never overflows the sector capacity.

    Issue #85: the returned size is floored by *minimum_size* when the caller
    names one, and by the DATE floor only as a last resort. The single
    ``_MIN_DATE_FONT_SIZE_MM`` floor used to apply to every kind of content, so
    a NAME measured with a spent couple-rail budget (``target_size`` of 0) came
    back at the date floor, fell below the declared name floor, and then became
    the generation-wide size through ``min(sizes)``.
    """
    floor = _MIN_DATE_FONT_SIZE_MM if minimum_size is None else max(
        _MIN_DATE_FONT_SIZE_MM, minimum_size
    )
    if not content or max_width <= 0.0:
        return max(floor, target_size)
    natural_at_one = estimate_emblem_text_width(content, 1.0)
    if natural_at_one <= 0.0:
        return max(floor, target_size)
    return max(
        floor,
        min(target_size, max_width / natural_at_one),
    )


def _fit_text_to_width(
    content: str,
    *,
    target_size: float,
    minimum_size: float,
    max_width: float,
    allow_ellipsis: bool = False,
) -> tuple[str, float, float]:
    """Fit text to a physical lane while retaining both identity ends."""
    available = max(max_width, 0.5 if not allow_ellipsis else 0.0)
    if not content or available <= 0:
        return "", max(minimum_size, 0.0), available

    natural_at_one = estimate_text_width(content, 1.0)
    size = target_size
    if natural_at_one > 0:
        size = min(target_size, available / natural_at_one)
    size = max(minimum_size, size)

    fitted = content
    if allow_ellipsis and estimate_text_width(fitted, size) > available:
        left = (len(content) + 1) // 2
        right = len(content) - left
        while left + right > 1:
            candidate = content[:left].rstrip() + "…" + content[len(content) - right:].lstrip()
            if estimate_text_width(candidate, size) <= available:
                fitted = candidate
                break
            if left >= right:
                left -= 1
            else:
                right -= 1
        else:
            fitted = "…" if estimate_text_width("…", size) <= available else ""
    return fitted, size, available


def _first_generation_line_layout(
    lines: list[tuple[str, bool, str]],
    *,
    text_start: float,
    text_end: float,
) -> list[tuple[tuple[str, bool, str], float]]:
    """Place first-generation text without collapsing readable radial lanes.

    Dates are optional when a compact page cannot sustain the requested
    spacing. Identity lines are retained first; if even those identities cannot
    occupy separate lanes, they are combined into one lane instead of sharing a
    radius. The latter keeps the data visible while avoiding an unreadable
    overlay on A4/A5 and custom small canvases.
    """
    radial_span = max(0.0, text_end - text_start)
    selected = list(lines)
    if len(selected) > 1:
        maximum_line_count = max(
            1,
            math.floor(
                (radial_span + 1e-9) / _DESCENDANT_FIRST_GEN_LINE_GAP_MM
            ) + 1,
        )
        if maximum_line_count < len(selected):
            identity_lines = [line for line in selected if line[1]]
            if len(identity_lines) > maximum_line_count:
                selected = [
                    (
                        " / ".join(line[0] for line in identity_lines),
                        True,
                        TEXT_DARK,
                    )
                ]
            else:
                # Drop optional date lanes before sacrificing either identity.
                selected = identity_lines

    if len(selected) <= 1:
        radii = [text_start + radial_span / 2.0] if selected else []
    elif radial_span / len(selected) >= _DESCENDANT_FIRST_GEN_LINE_GAP_MM:
        # Preserve the generous full-span composition when it is already
        # readable; this avoids shrinking the established A0 layout.
        radii = [
            text_start + radial_span * (index + 0.5) / len(selected)
            for index in range(len(selected))
        ]
    else:
        maximum_line_gap = radial_span / (len(selected) - 1)
        preferred_line_gap = max(
            _DESCENDANT_FIRST_GEN_LINE_GAP_MM,
            radial_span / (len(selected) + 1),
        )
        line_gap = min(preferred_line_gap, maximum_line_gap)
        first_line_offset = (
            radial_span - line_gap * (len(selected) - 1)
        ) / 2.0
        radii = [
            text_start + first_line_offset + line_gap * index
            for index in range(len(selected))
        ]

    return list(zip(selected, radii))


def _fit_couple_to_width(
    child_label: str,
    spouse_label: str,
    *,
    target_size: float,
    minimum_size: float,
    max_width: float,
) -> tuple[str, float, float]:
    """Fit a compact couple label while retaining both identities and ``×``."""
    separator = " × "
    combined = f"{child_label}{separator}{spouse_label}"
    natural_at_one = estimate_text_width(combined, 1.0)
    fitted_size = target_size
    if natural_at_one > 0:
        fitted_size = min(target_size, max_width / natural_at_one)
    if fitted_size >= minimum_size:
        return combined, fitted_size, max_width

    separator_width = estimate_text_width(separator, minimum_size)
    label_width = max(0.0, (max_width - separator_width) / 2.0)
    child_fitted, _size, _width = _fit_text_to_width(
        child_label,
        target_size=minimum_size,
        minimum_size=minimum_size,
        max_width=label_width,
    )
    spouse_fitted, _size, _width = _fit_text_to_width(
        spouse_label,
        target_size=minimum_size,
        minimum_size=minimum_size,
        max_width=label_width,
    )
    if not child_fitted or not spouse_fitted:
        return "", minimum_size, max_width
    return f"{child_fitted}{separator}{spouse_fitted}", minimum_size, max_width


def _maximum_medallion_radius(
    *,
    inner_radius: float,
    outer_radius: float,
    sweep_angle: float,
    occupants: int = 1,
    edge: str = "outer",
    margin: float = 0.8,
) -> float:
    """Solve the largest border radius fitting a sector at one ring edge."""
    radial_cap = max(0.0, (outer_radius - inner_radius - 2 * margin) / 2.0)
    low, high = 0.0, radial_cap
    occupants = max(1, occupants)
    for _ in range(32):
        radius = (low + high) / 2.0
        center_radius = (
            outer_radius - margin - radius
            if edge == "outer"
            else inner_radius + margin + radius
        )
        tangent_capacity = max(
            0.0,
            2.0 * center_radius * math.sin(math.radians(max(sweep_angle, 0.0) / 2.0))
            - 2.0 * margin,
        )
        required = 2.0 * radius if occupants == 1 else (4.3 * radius)
        if required <= tangent_capacity:
            low = radius
        else:
            high = radius
    return low


def _ancestor_content_geometry(
    *,
    generation: int,
    inner_radius: float,
    outer_radius: float,
    fan_outer_radius: float,
    sweep_angle: float,
    max_image_r: float | None = None,
) -> tuple[float, float, float, float, float, float, bool, bool]:
    """Return ring-relative placement and density-aware ancestor styling.

    The original mockup coordinates were global fractions of a three-ring fan.
    Reusing those fractions with a different generation count moved content into
    neighbouring rings. Local fractions preserve the three-ring hierarchy while
    adapting to every supported ring depth.
    """
    ring_depth = max(outer_radius - inner_radius, 0.0)
    portrait_fractions = {1: 0.365, 2: 0.353, 3: 0.280}
    name_fractions = {1: 0.652, 2: 0.684, 3: 0.630}
    life_fractions = {1: 0.826, 2: 0.841, 3: 0.761}
    portrait_r = inner_radius + ring_depth * portrait_fractions.get(generation, 0.28)
    name_r = inner_radius + ring_depth * name_fractions.get(generation, 0.58)
    life_r = inner_radius + ring_depth * life_fractions.get(generation, 0.78)

    # Give the publication-facing ancestor portraits more presence while
    # leaving the actual radius bounded by each ring's radial and tangent
    # capacity. The G2 reference was 20/600, which made portraits recede on A0.
    base_image_ratios = {1: 30 / 600, 2: 25 / 600, 3: 18 / 600}
    base_name_ratios = {1: 12 / 600, 2: 12 / 600, 3: 10.5 / 600}
    base_life_ratios = {1: 9.5 / 600, 2: 9.5 / 600, 3: 8.5 / 600}
    base_image_r = base_image_ratios.get(
        generation, (15 / 600) * (0.86 ** (generation - 3))
    ) * fan_outer_radius
    base_name_size = base_name_ratios.get(
        generation, (10 / 600) * (0.90 ** (generation - 3))
    ) * fan_outer_radius
    base_life_size = base_life_ratios.get(
        generation, (8.5 / 600) * (0.90 ** (generation - 3))
    ) * fan_outer_radius

    # Keep medallions inside both their radial ring and angular lane. For the
    # dense fourth and fifth rings, solve against the actual sector and hug the
    # inner edge so the remaining radial depth is reserved for labels.
    angular_lane = portrait_r * math.radians(max(sweep_angle, 0.0))
    if generation >= 4:
        image_r = _maximum_medallion_radius(
            inner_radius=inner_radius,
            outer_radius=outer_radius,
            sweep_angle=sweep_angle,
            edge="inner",
            margin=0.8,
        )
        portrait_r = inner_radius + 0.8 + image_r
    else:
        image_r = min(base_image_r, ring_depth * 0.24, angular_lane * 0.22)
    # A relative cap keeps the visual hierarchy monotonic: deeper rings may
    # never render a medallion larger than the previous generation's, even
    # when their sector (deepest ring, still sparse sweep) could hold one.
    # The cap is a min(), never a replacement, so genuinely narrow dense
    # sectors keep the tangent solution from the edge="inner" path.
    if max_image_r is not None:
        image_r = min(image_r, max_image_r)
    name_size = min(base_name_size, ring_depth * 0.12, angular_lane * 0.36)
    life_size = min(base_life_size, ring_depth * 0.10, angular_lane * 0.30)
    # Per-generation caps ensure a monotonic font hierarchy: deeper
    # generations always have a strictly smaller maximum name size than
    # shallower ones, regardless of how much radial width the medallion
    # leaves.  Without this, G4/G5 (small medallions, more text width)
    # can render at a larger font than G3 (large medallion, less width).
    _name_caps = {1: 7.0, 2: 6.0, 3: 5.0, 4: 4.2, 5: 3.5}
    _life_caps = {1: 5.5, 2: 4.8, 3: 4.0, 4: 3.4, 5: 2.8}
    name_cap = _name_caps.get(generation, 3.0)
    life_cap = _life_caps.get(generation, 2.5)
    name_size = max(min(name_size, name_cap), 2.8)
    life_size = max(min(life_size, life_cap), 2.5)

    text_start = portrait_r + image_r + 2.0
    text_available = max(0.0, outer_radius - 1.5 - text_start)
    # A0 has ample radial depth in generation five despite its 2.688° sweep.
    # Protect names through generation five whenever a useful radial lane exists;
    # deeper rings retain the stricter density degradation policy.
    show_text = (
        generation <= 4
    ) or (
        generation == 5 and text_available >= 12.0 and angular_lane >= 4.0
    ) or (
        generation > 5 and sweep_angle >= 4.0 and name_size >= 1.4
    )
    show_medallion = sweep_angle >= 2.0 and image_r >= 0.8
    return (
        portrait_r,
        name_r,
        life_r,
        image_r,
        name_size,
        life_size,
        show_text,
        show_medallion,
    )


# ---------------------------------------------------------------------------
# Ancestor fan placement
# ---------------------------------------------------------------------------

_ANCESTOR_HALF_SPAN_DEG = 86.0  # mockup: 172° total, 4° waist gap per side
_ANCESTOR_MARRIAGE_BAND_MM = 8.0


def _ancestor_ring_weights(num_gens: int) -> list[float]:
    """Progressive radial weights for ``num_gens`` ancestor rings.

    Issue #67 tuning: G3 is reduced 10% below its original weight
    (1.31 -> 1.179) while G4 is boosted 10% above the first correction
    (1.90 -> 2.09), giving the fourth ring even more radial depth.
    G1/G2 keep the original formula and mockup proportions. G5 carries
    the original G5/G4 ratio (2.02 / 1.90) above the tuned G4 so the
    monotonic ring hierarchy survives in five-generation layouts, and
    deeper rings keep the original quadratic growth.
    """
    weights = [1.0 + 0.105 * i + 0.05 * i * (i - 1) for i in range(num_gens)]
    if num_gens >= 3:
        weights[2] = 1.31 * 0.9
    if num_gens >= 4:
        weights[3] = 1.90 * 1.1
    if num_gens >= 5:
        weights[4] = (1.90 * 1.1) * (2.02 / 1.90)
    return weights


def layout_ancestors(
    canvas: ChartCanvas,
    ancestor_slots: tuple[tuple, ...],
    *,
    occupations: dict[str, tuple[Occupation, ...]] | None = None,
    occupation_maximum: int = 2,
    show_occupation_count: bool = False,
    show_highlight_markers: bool = False,
    ancestor_marriages: tuple = (),
    show_ancestor_marriages: bool = False,
) -> SceneNode:
    """Place ancestor fan sectors in the upper half-circle.

    ancestor_slots is a flat tuple of (position_id, label, dates_label) triples.
    Position IDs following the pattern "ancestor-{lineage}-{gen}-{index}"
    are parsed to determine generation and lineage for coloring.
    Empty position_id means an empty/unknown slot (blank sector).

    Generates:
    - Colored annular sectors with mockup palette colors
    - Curved text labels (ScenePathText) along arc paths
    - A second curved arc with life-year dates
    - Small medallion circles with initials at the outer edge of each sector
    - Lineage labels (LIGNÉE <surname>) at the gap between the two halves

    Highlight markers are opt-in so publication views do not expose tag
    annotations unless explicitly requested.
    """
    if not ancestor_slots:
        return SceneNode(children=())

    cx = canvas.center_cx_mm
    cy = canvas.center_cy_mm
    inner_r = canvas.ancestor_inner_radius_mm
    outer_r = canvas.ancestor_outer_radius_mm

    # Parse all slots to get
    # (pid, lineage, generation, label, dates_label, portrait_data_uri).
    parsed: list[tuple[str, str, int, str, str, str | None, bool, bool]] = []
    for entry in ancestor_slots:
        if len(entry) >= 4:
            pid, label, dates_label, portrait = (
                entry[0], entry[1], entry[2], entry[3]
            )
            highlighted = (
                bool(entry[4])
                if show_highlight_markers and len(entry) >= 5
                else False
            )
            source_ok_dates = bool(entry[5]) if len(entry) >= 6 else False
        elif len(entry) == 3:
            pid, label, dates_label = entry[0], entry[1], entry[2]
            portrait = None
            highlighted = False
            source_ok_dates = False
        elif len(entry) >= 2:
            # Backward-compatible 2-tuple (position_id, label)
            pid, label = entry[0], entry[1]
            dates_label = ""
            portrait = None
            highlighted = False
            source_ok_dates = False
        else:
            continue
        info = _parse_position_id(pid)
        if info:
            lineage, gen = info
        else:
            # Fallback: determine from position in list
            lineage = "a"
            gen = 1
        parsed.append((pid, lineage, gen, label, dates_label, portrait, highlighted, source_ok_dates))

    marriage_labels: dict[tuple[int, str, int], tuple[str, bool]] = {}
    for marriage in ancestor_marriages:
        if hasattr(marriage, "generation"):
            key = (marriage.generation, marriage.lineage, marriage.index)
            label = marriage.label
            source_ok = bool(getattr(marriage, "source_ok", False))
        else:
            generation, lineage, index, label = marriage[:4]
            source_ok = bool(marriage[4]) if len(marriage) >= 5 else False
            key = (generation, lineage, index)
        marriage_labels[key] = (label, source_ok)

    # Determine actual generations present
    max_gen = max(g for _, _, g, _, _, _, _, _ in parsed) if parsed else 1
    num_gens = max_gen

    total_depth = outer_r - inner_r
    # Mockup ancestor rings widen outwards: 113 px, 125 px, 148 px.
    # The formula reproduces those proportions for three generations and
    # degrades progressively for deeper configurations.
    marriage_band_width = (
        min(_ANCESTOR_MARRIAGE_BAND_MM, total_depth / max(num_gens * 3.0, 1.0))
        if show_ancestor_marriages and num_gens > 0
        else 0.0
    )
    person_depth = max(0.0, total_depth - num_gens * marriage_band_width)
    if num_gens > 0:
        weights = _ancestor_ring_weights(num_gens)
        total_weight = sum(weights)
        ring_widths = [person_depth * weight / total_weight for weight in weights]
    else:
        ring_widths = [person_depth]

    children: list = []

    # Relative medallion cap for monotonic generations (issue #76): the
    # smallest portrait radius of the previous generation bounds this one.
    # Deeper rings may fit a wider medallion in their sparse sectors; the
    # cap keeps the visual hierarchy strictly non-increasing outwards.
    previous_min_image_r: float | None = None

    # Collect the gen-1 surname per lineage for the LIGNÉE labels.
    lineage_surnames: dict[str, str] = {}
    for pid, lineage, gen, label, _dates, _portrait, _highlighted, _source_ok_dates in parsed:
        if gen == 1 and label:
            # Label is "Surname, Given…" — take the part before the comma.
            if ", " in label:
                surname = label.split(", ", 1)[0]
            elif "," in label:
                surname = label.split(",", 1)[0]
            else:
                # Plain "Given Surname" — last word is the surname.
                surname = label.split()[-1] if label.split() else ""
            surname = surname.strip()
            if surname:
                lineage_surnames.setdefault(lineage, surname)

    # Group slots by generation
    radial_cursor = inner_r
    for gen in range(1, num_gens + 1):
        marriage_inner = radial_cursor
        marriage_outer = marriage_inner + marriage_band_width
        if show_ancestor_marriages and marriage_band_width > 0.0:
            radial_cursor = marriage_outer
        gen_inner = radial_cursor
        ring_width = ring_widths[gen - 1]
        gen_outer = gen_inner + ring_width - _RING_GAP_MM
        radial_cursor = gen_inner + ring_width

        gen_slots = [
            (pid, lin, lbl, dt, portrait, highlighted, source_ok_dates)
            for pid, lin, g, lbl, dt, portrait, highlighted, source_ok_dates in parsed
            if g == gen
        ]
        if not gen_slots:
            continue

        # Split into lineage a (left: -90° to 0°) and lineage b (right: 0° to 90°)
        slots_a = [s for s in gen_slots if s[1] == "a"]
        slots_b = [s for s in gen_slots if s[1] == "b"]

        # If no lineage info (all same), split by index
        if not slots_b and slots_a:
            half = len(gen_slots) // 2
            slots_a = gen_slots[:half]
            slots_b = gen_slots[half:]

        sweep_a = _ANCESTOR_HALF_SPAN_DEG / max(len(slots_a), 1) if slots_a else 0
        sweep_b = _ANCESTOR_HALF_SPAN_DEG / max(len(slots_b), 1) if slots_b else 0

        # One name size is shared by every visible label in a generation.
        # Measure the complete label against its own cell first, then use the
        # most constrained result for the whole generation. This makes the
        # longest label (rather than a local fallback) determine readability.
        generation_name_sizes: dict[int, float] = {}
        generation_date_sizes: dict[int, float] = {}
        generation_candidates: list[float] = []
        for candidate_slots, candidate_sweep in (
            (slots_a, sweep_a),
            (slots_b, sweep_b),
        ):
            for (
                _pid,
                _lineage,
                candidate_label,
                _dates,
                candidate_portrait,
                _highlighted,
                _source_ok_dates,
            ) in candidate_slots:
                if not candidate_label:
                    continue
                (
                    candidate_med_position,
                    candidate_name_r,
                    _candidate_life_r,
                    candidate_image_r,
                    candidate_font_size,
                    _candidate_life_font,
                    candidate_show_text,
                    _candidate_show_medallion,
                ) = _ancestor_content_geometry(
                    generation=gen,
                    inner_radius=gen_inner,
                    outer_radius=gen_outer,
                    fan_outer_radius=outer_r,
                    sweep_angle=candidate_sweep,
                    max_image_r=previous_min_image_r,
                )
                if not candidate_show_text:
                    continue
                candidate_medallion_r = (
                    candidate_image_r * (26 / 24)
                    if candidate_portrait and gen < 4
                    else candidate_image_r
                )
                if candidate_sweep < 15.0:
                    if gen == 3:
                        # G3 is tangent in narrow sectors after the accepted
                        # orientation change; other narrow rings stay radial.
                        _candidate_text_r, candidate_width = (
                            _ancestor_tangent_name_lane(
                                name_radius=candidate_name_r,
                                sweep_angle=candidate_sweep,
                            )
                            if gen == 3
                            else _ancestor_radial_name_lane(
                                medallion_position=candidate_med_position,
                                medallion_radius=candidate_medallion_r,
                                outer_radius=gen_outer,
                            )
                        )
                    else:
                        _candidate_text_r, candidate_width = _ancestor_radial_name_lane(
                            medallion_position=candidate_med_position,
                            medallion_radius=candidate_medallion_r,
                            outer_radius=gen_outer,
                        )
                elif gen == 3:
                    _candidate_text_r, candidate_width = _ancestor_radial_name_lane(
                        medallion_position=candidate_med_position,
                        medallion_radius=candidate_medallion_r,
                        outer_radius=gen_outer,
                    )
                else:
                    candidate_width = _ancestor_arc_text_capacity(
                        text_radius=candidate_name_r,
                        sweep_angle=candidate_sweep,
                    )
                generation_candidates.append(
                    _font_size_for_width(
                        candidate_label,
                        target_size=candidate_font_size,
                        max_width=candidate_width,
                    )
                )
        if generation_candidates:
            generation_name_sizes[gen] = min(generation_candidates)
            generation_date_sizes[gen] = _date_font_size(generation_name_sizes[gen])

        # Marriage sectors are emitted after the shared name size is known so
        # their labels stay at or below the individuals they concern (issue
        # #56): the smallest marriage fit of the ring and the shared name size
        # both cap the single font used for this generation's band. Sectors are
        # always emitted — an unlabeled lineage keeps its colored band instead
        # of leaving a transparent radial hole where the width was reserved.
        if show_ancestor_marriages and marriage_band_width > 0.0:
            marriage_name_cap = generation_name_sizes.get(gen)
            for lineage, slot_count in (("a", len(slots_a)), ("b", len(slots_b))):
                marriage_count = (slot_count + 1) // 2
                if marriage_count == 0:
                    continue
                marriage_sweep = _ANCESTOR_HALF_SPAN_DEG / marriage_count
                labels = [
                    marriage_labels.get((gen, lineage, marriage_index), ("", False))[0]
                    for marriage_index in range(marriage_count)
                ]
                source_ok_labels = [
                    marriage_labels.get((gen, lineage, marriage_index), ("", False))[1]
                    for marriage_index in range(marriage_count)
                ]
                marriage_sizes: list[float] = []
                for label in labels:
                    if not label:
                        continue
                    text_radius = (marriage_inner + marriage_outer) / 2.0
                    capacity = _ancestor_arc_text_capacity(
                        text_radius=text_radius,
                        sweep_angle=marriage_sweep,
                    )
                    marriage_sizes.append(_font_size_for_width(
                        label,
                        target_size=min(
                            2.8,
                            max(0.8, (marriage_outer - marriage_inner) * 0.42),
                        ),
                        max_width=capacity,
                    ))
                shared_size = None
                if marriage_sizes:
                    shared_size = min(marriage_sizes)
                    if marriage_name_cap is not None:
                        shared_size = min(shared_size, marriage_name_cap)
                for marriage_index in range(marriage_count):
                    start_angle = (
                        -_ANCESTOR_HALF_SPAN_DEG + marriage_index * marriage_sweep
                        if lineage == "a"
                        else marriage_index * marriage_sweep
                    )
                    _emit_ancestor_marriage_sector(
                        children,
                        cx,
                        cy,
                        marriage_inner,
                        marriage_outer,
                        start_angle,
                        marriage_sweep,
                        gen,
                        lineage,
                        labels[marriage_index],
                        source_ok=source_ok_labels[marriage_index],
                        font_size=shared_size,
                    )

        # Place lineage a (paternal, left side: -90° to 0°)
        gen_medallion_radii: list[float] = []
        for i, (pid, _, label, dates_label, portrait, highlighted, source_ok_dates) in enumerate(slots_a):
            start_angle = -_ANCESTOR_HALF_SPAN_DEG + i * sweep_a
            emitted = _emit_ancestor_sector(
                children, cx, cy, gen_inner, gen_outer,
                start_angle, sweep_a, outer_r,
                gen, "a", label, dates_label, portrait, highlighted,
                occupations=occupations.get(pid, ()) if occupations else (),
                occupation_maximum=occupation_maximum,
                show_occupation_count=show_occupation_count,
                source_ok_dates=source_ok_dates,
                name_font_size=generation_name_sizes.get(gen),
                date_font_size=generation_date_sizes.get(gen),
                max_image_r=previous_min_image_r,
            )
            if emitted is not None:
                gen_medallion_radii.append(emitted)

        # Place lineage b (maternal, right side: 0° to 90°)
        for i, (pid, _, label, dates_label, portrait, highlighted, source_ok_dates) in enumerate(slots_b):
            start_angle = 0.0 + i * sweep_b
            emitted = _emit_ancestor_sector(
                children, cx, cy, gen_inner, gen_outer,
                start_angle, sweep_b, outer_r,
                gen, "b", label, dates_label, portrait, highlighted,
                occupations=occupations.get(pid, ()) if occupations else (),
                occupation_maximum=occupation_maximum,
                show_occupation_count=show_occupation_count,
                source_ok_dates=source_ok_dates,
                name_font_size=generation_name_sizes.get(gen),
                date_font_size=generation_date_sizes.get(gen),
                max_image_r=previous_min_image_r,
            )
            if emitted is not None:
                gen_medallion_radii.append(emitted)
        # Chain the cap only from generation three onward: G1-G3 keep their
        # established mockup proportions exactly (issue #76 regression
        # contract), and every deeper ring is bounded by the smallest
        # medallion actually drawn in the previous generation.
        if gen >= 3 and gen_medallion_radii:
            previous_min_image_r = min(gen_medallion_radii)

    return SceneNode(children=tuple(children))


def _emit_ancestor_marriage_sector(
    children: list,
    cx: float,
    cy: float,
    inner_r: float,
    outer_r: float,
    start_angle: float,
    sweep: float,
    generation: int,
    lineage: str,
    label: str,
    source_ok: bool = False,
    font_size: float | None = None,
) -> None:
    """Emit one optional inter-generation sector for a parent couple.

    ``font_size`` carries the generation-wide shared size (capped by the
    generation name size, issue #56); when omitted the sector falls back to
    its local fit.
    """
    children.append(SceneSector(
        inner_radius=inner_r,
        outer_radius=outer_r,
        start_angle=start_angle,
        sweep_angle=sweep,
        fill=ancestor_fill(generation, lineage),
        stroke=SECTOR_STROKE,
        stroke_width=SECTOR_STROKE_WIDTH,
        cx=cx,
        cy=cy,
    ))
    if not label:
        return

    text_radius = (inner_r + outer_r) / 2.0
    capacity = _ancestor_arc_text_capacity(
        text_radius=text_radius,
        sweep_angle=sweep,
    )
    if font_size is None:
        font_size = _font_size_for_width(
            label,
            target_size=min(2.8, max(0.8, (outer_r - inner_r) * 0.42)),
            max_width=capacity,
        )
    children.append(ScenePathText(
        path=_arc_text_path(
            cx,
            cy,
            text_radius,
            start_angle,
            start_angle + sweep,
            lower=False,
        ),
        content=label,
        font_size=font_size,
        fill=SOURCE_OK_DATE_FILL if source_ok else TEXT_DARK,
        max_width=capacity,
    ))


def _occupation_label(
    jobs: tuple[Occupation, ...], limit: int, count: bool, size: float, width: float,
) -> str:
    """Keep whole trades first. Never return an orphan count or a tiny fragment."""
    selected = []
    label = ""
    for job in jobs:
        trial = sorted([*selected, job], key=lambda item: item.order)
        candidate = " · ".join(item.label for item in trial)
        if estimate_text_width(candidate, size) <= width:
            selected, label = trial, candidate
            if len(selected) == limit:
                break
    if selected:
        if count and len(jobs) > len(selected):
            extra = f"{label} +{len(jobs) - len(selected)}"
            if estimate_text_width(extra, size) <= width:
                return extra
        return label

    # Reserve a full em for the ellipsis. Prefer a word boundary; very long
    # single words still need a meaningful prefix. Work only up to the edge.
    if not jobs:
        return ""
    text = jobs[0].label
    used = size
    for index, char in enumerate(text):
        used += estimate_text_width(char, size)
        if used > width:
            prefix = text[:index].rstrip()
            words = prefix.rpartition(" ")[0]
            if char != " " and len(words) >= 5 and not text[:index].endswith(" "):
                prefix = words
            if prefix.rpartition(" ")[2].casefold() in {"de", "des", "du", "à", "et", "of", "and"}:
                prefix = prefix.rpartition(" ")[0]
            return prefix + "…" if len(prefix) >= 5 else ""
    return ""


def _occupation_text(
    jobs: tuple[Occupation, ...], limit: int, count: bool, *,
    cx: float, cy: float, angle: float, sweep: float, inner: float, outer: float,
    portrait_r: float, portrait_extent: float, name_r: float, name_size: float,
    date_r: float, date_size: float, radial_offset: float | None,
) -> SceneText | None:
    """Fit a supplementary baseline inside the wedge without moving any label.

    Work in local radial/tangential coordinates. Constrain the entire ink box
    against both rays and the outer circle, not just its midpoint or arc length.
    """
    slope = math.tan(math.radians(sweep / 2))
    if slope <= 0:
        return None
    edge = outer - 0.35
    target = min(4.0, name_size * 0.8, max(2.0, date_size) if date_size else name_size)
    portrait_edge = portrait_r + portrait_extent
    if radial_offset is None:
        # Try the name/portrait gap first, then the strip inside the portrait,
        # then outside the dates. A straight line tangent to the inner arc
        # clears the circular portrait at its middle, not at its endpoints.
        name_edge = name_r - name_size * 0.75 - 0.3
        outside = max(name_r + name_size, date_r + date_size if date_size else 0) + 0.3
        lanes = (
            (portrait_edge, name_edge - 0.5, name_edge),
            (inner + 0.25, portrait_r - portrait_extent, name_edge),
            (max(outside, portrait_edge), edge - 0.5, edge),
        )
        for start, stop, boundary in lanes:
            size = min(target, (stop - start) / 1.25)
            if size < 2.0:
                continue
            radius = start + 0.3 * size
            half_chord = math.sqrt(max(0.0, boundary**2 - (radius + 0.95 * size)**2))
            width = 2 * min(start * slope, half_chord) - 1.2
            if width > 0:
                x, y = _polar(cx, cy, radius, angle)
                break
        else:
            # Shallow inner rings can have ample space beside the portrait.
            # Keep even the furthest corner inside the name's inner circle.
            start = inner + 0.4
            size = min(target, (name_edge - start) / 1.5)
            if size < 2.0:
                return None
            span = math.sqrt(max(0.0, name_edge**2 - (start + 1.25 * size)**2))
            end = min(start * slope, span)
            width = end - portrait_extent - 1.2
            offset = (end + portrait_extent) / 2
            base = _polar(cx, cy, start + 0.3 * size, angle)
            x, y = _tangent_offset(*base, angle, offset if angle < 0 else -offset)
        rotation = _upright_tangent_rotation(angle)
    else:
        # Use the free side below the existing tracks in reading direction.
        # On the left this is the name side, on the right it is the date side.
        start = portrait_edge + 0.6
        occupied = radial_offset + 0.35 * max(name_size, date_size) + 0.4
        size = min(target, (start * slope - occupied - 0.4) / 1.3)
        if size < 2.0:
            return None
        offset = occupied + size
        end = math.sqrt(max(0.0, edge**2 - (offset + 0.3 * size)**2))
        width = end - start - 1.2
        base = _polar(cx, cy, (start + end) / 2, angle)
        x, y = _tangent_offset(*base, angle, -offset if angle < 0 else offset)
        rotation = _outward_radial_rotation(angle)
    if width <= 0:
        return None
    label = _occupation_label(jobs, limit, count, size, width / 1.08)
    if not label:
        return None
    return SceneText(x=x, y=y, content=label, font_size=size, fill=TEXT_GREY,
                     anchor="middle", rotation=rotation, max_width=width, italic=True)


def _emit_ancestor_sector(
    children: list,
    cx: float, cy: float,
    inner_r: float, outer_r: float,
    start_angle: float, sweep: float,
    fan_outer_r: float,
    gen: int, lineage: str,
    label: str,
    dates_label: str = "",
    portrait: str | None = None,
    highlighted: bool = False,
    source_ok_dates: bool = False,
    name_font_size: float | None = None,
    date_font_size: float | None = None,
    max_image_r: float | None = None,
    occupations: tuple[Occupation, ...] = (),
    occupation_maximum: int = 2,
    show_occupation_count: bool = False,
) -> float | None:
    """Emit one ancestor sector with fill, curved label, dates, and medallion.

    Returns the content image radius (``image_r``) when a medallion circle
    was emitted, ``None`` otherwise — the caller chains these into the
    per-generation cap that keeps the visual hierarchy monotonic in the
    ``image_r`` space across all rings (issue #76).
    """
    end_angle = start_angle + sweep
    mid_angle = start_angle + sweep / 2.0

    fill = ancestor_fill(gen, lineage)
    if not label:
        # Empty slot — use a neutral light fill
        fill = "#F0EEE6"

    children.append(SceneSector(
        inner_radius=inner_r,
        outer_radius=outer_r,
        start_angle=start_angle,
        sweep_angle=sweep,
        fill=fill,
        stroke=SECTOR_STROKE,
        stroke_width=SECTOR_STROKE_WIDTH,
        cx=cx,
        cy=cy,
    ))

    if not label:
        return

    (
        med_r_pos,
        name_r,
        life_r,
        image_r,
        font_size,
        life_font,
        show_text,
        show_medallion,
    ) = _ancestor_content_geometry(
        generation=gen,
        inner_radius=inner_r,
        outer_radius=outer_r,
        fan_outer_radius=fan_outer_r,
        sweep_angle=sweep,
        max_image_r=max_image_r,
    )
    # Narrow sectors need true radial text; broad sectors retain curved labels.
    use_radial = sweep < 15.0
    adaptive_tracks = use_radial and gen >= 3
    if gen >= 4:
        med_r = image_r
        portrait_image_r = image_r * (24 / 26)
    else:
        med_r = image_r * (26 / 24) if portrait else image_r
        portrait_image_r = image_r

    effective_name_size = (
        name_font_size if name_font_size is not None else font_size
    )
    effective_date_size = (
        date_font_size
        if date_font_size is not None
        else _date_font_size(effective_name_size)
    )

    if show_text and gen == 3:
        # Rotate only the G3 name by 90 degrees from the standard orientation
        # for this sector. Dates keep their established tangent rail below.
        effective_name_size = (
            name_font_size if name_font_size is not None else font_size
        )
        standard_name_is_radial = use_radial
        target_name_is_radial = not standard_name_is_radial
        if target_name_is_radial:
            name_lane_r, name_lane_width = _ancestor_radial_name_lane(
                medallion_position=med_r_pos,
                medallion_radius=med_r,
                outer_radius=outer_r,
            )
            name_rotation = _outward_radial_rotation(mid_angle)
        else:
            name_lane_r, name_lane_width = _ancestor_tangent_name_lane(
                name_radius=name_r,
                sweep_angle=sweep,
            )
            name_rotation = _upright_tangent_rotation(mid_angle)
        name_x, name_y = _polar(cx, cy, name_lane_r, mid_angle)
        children.append(SceneText(
            x=name_x,
            y=name_y,
            content=label,
            font_size=effective_name_size,
            fill=TEXT_DARK,
            anchor="middle",
            rotation=name_rotation,
            max_width=name_lane_width,
        ))
        if dates_label and effective_date_size > 0.0:
            life_path = _arc_text_path(
                cx,
                cy,
                life_r,
                start_angle,
                end_angle,
                lower=False,
            )
            children.append(ScenePathText(
                path=life_path,
                content=dates_label,
                font_size=effective_date_size,
                fill=SOURCE_OK_DATE_FILL if source_ok_dates else TEXT_GREY,
                max_width=_ancestor_arc_text_capacity(
                    text_radius=life_r,
                    sweep_angle=sweep,
                ),
            ))
    elif show_text and adaptive_tracks:
        text_start = med_r_pos + med_r + 2.0
        text_end = outer_r - 1.5
        text_width = max(0.0, text_end - text_start)
        text_r = (text_start + text_end) / 2.0
        base_x, base_y = _polar(cx, cy, text_r, mid_angle)
        rot = _outward_radial_rotation(mid_angle)
        lane_offset = max(effective_name_size, effective_date_size) * 0.58

        # --- Name fitting -------------------------------------------------
        # Fit the full label on one line first.  If the result is badly
        # shrunk (the large G3 medallion eats radial width), split into two
        # lines: given name above, surname below.  Each shorter line fits
        # at a larger font size, which keeps the hierarchy monotonic across
        # generations instead of letting G4/G5 (small medallions, more
        # text width) render larger than G3.
        fitted_name, fitted_name_size, name_width = _fit_text_to_width(
            label,
            target_size=effective_name_size,
            minimum_size=effective_name_size,
            max_width=text_width,
            allow_ellipsis=False,
        )
        use_two_lines = False
        two_line_size = 0.0
        fitted_given = ""
        fitted_surname = ""
        given_width = 0.0
        surname_width = 0.0
        if fitted_name_size < font_size * 0.75 and ", " in label:
            surname_part, given_part = label.split(", ", 1)
            fitted_given, given_size, given_width = _fit_text_to_width(
                given_part,
                target_size=effective_name_size,
                minimum_size=effective_name_size,
                max_width=text_width,
                allow_ellipsis=False,
            )
            fitted_surname, surname_size, surname_width = _fit_text_to_width(
                surname_part,
                target_size=effective_name_size,
                minimum_size=effective_name_size,
                max_width=text_width,
                allow_ellipsis=False,
            )
            two_line_size = min(given_size, surname_size)
            if two_line_size > fitted_name_size * 1.15:
                use_two_lines = True

        effective_name_size = (
            name_font_size
            if name_font_size is not None
            else (two_line_size if use_two_lines else fitted_name_size)
        )
        if use_two_lines:
            two_line_size = effective_name_size

        if use_two_lines:
            line_h = two_line_size * 1.3
            gx, gy = _tangent_offset(base_x, base_y, mid_angle, -line_h)
            sx, sy = _tangent_offset(base_x, base_y, mid_angle, 0.0)
            if fitted_given:
                children.append(SceneText(
                    x=gx, y=gy,
                    content=fitted_given,
                    font_size=two_line_size,
                    fill=TEXT_DARK,
                    anchor="middle",
                    rotation=rot,
                    max_width=given_width,
                ))
            if fitted_surname:
                children.append(SceneText(
                    x=sx, y=sy,
                    content=fitted_surname,
                    font_size=two_line_size,
                    fill=TEXT_DARK,
                    anchor="middle",
                    rotation=rot,
                    max_width=surname_width,
                ))
        elif fitted_name:
            name_x, name_y = _tangent_offset(
                base_x, base_y, mid_angle, -lane_offset,
            )
            children.append(SceneText(
                x=name_x,
                y=name_y,
                content=fitted_name,
                font_size=fitted_name_size,
                fill=TEXT_DARK,
                anchor="middle",
                rotation=rot,
                max_width=name_width,
            ))

        # --- Dates --------------------------------------------------------
        # Date font must never exceed the name font.
        if dates_label and effective_date_size > 0.0:
            date_target = effective_date_size
            if use_two_lines:
                dx, dy = _tangent_offset(
                    base_x, base_y, mid_angle, line_h,
                )
            else:
                dx, dy = _tangent_offset(
                    base_x, base_y, mid_angle, lane_offset,
                )
            fitted_dates, fitted_date_size, date_width = _fit_text_to_width(
                dates_label,
                target_size=date_target,
                minimum_size=effective_date_size,
                max_width=text_width,
                allow_ellipsis=False,
            )
            if fitted_dates:
                children.append(SceneText(
                    x=dx,
                    y=dy,
                    content=fitted_dates,
                    font_size=effective_date_size,
                    fill=SOURCE_OK_DATE_FILL if source_ok_dates else TEXT_GREY,
                    anchor="middle",
                    rotation=rot,
                    max_width=date_width,
                ))
    elif show_text and use_radial:
        _radial_text_r, radial_width = _ancestor_radial_name_lane(
            medallion_position=med_r_pos,
            medallion_radius=med_r,
            outer_radius=outer_r,
        )
        tx, ty = _polar(cx, cy, name_r, mid_angle)
        rot = _outward_radial_rotation(mid_angle)
        children.append(SceneText(
            x=tx, y=ty,
            content=label,
            font_size=effective_name_size,
            fill=TEXT_DARK,
            anchor="middle",
            rotation=rot,
            max_width=radial_width,
        ))
        if dates_label and effective_date_size > 0.0:
            ltx, lty = _polar(cx, cy, life_r, mid_angle)
            children.append(SceneText(
                x=ltx, y=lty,
                content=dates_label,
                font_size=effective_date_size,
                fill=SOURCE_OK_DATE_FILL if source_ok_dates else TEXT_GREY,
                anchor="middle",
                max_width=radial_width,
                rotation=rot,
            ))
    elif show_text:
        path = _arc_text_path(cx, cy, name_r, start_angle, end_angle, lower=False)
        children.append(ScenePathText(
            path=path,
            content=label,
            font_size=effective_name_size,
            fill=TEXT_DARK,
            max_width=_ancestor_arc_text_capacity(
                text_radius=name_r,
                sweep_angle=sweep,
            ),
        ))
        if dates_label and effective_date_size > 0.0:
            life_path = _arc_text_path(cx, cy, life_r, start_angle, end_angle, lower=False)
            children.append(ScenePathText(
                path=life_path,
                content=dates_label,
                font_size=effective_date_size,
                fill=SOURCE_OK_DATE_FILL if source_ok_dates else TEXT_GREY,
                max_width=_ancestor_arc_text_capacity(
                    text_radius=life_r,
                    sweep_angle=sweep,
                ),
            ))

    # The rare wide G3 and narrow G1/G2 layouts have crossing tracks. Do
    # not infer a free lane there. Only add text after primary sizing is final.
    radial = adaptive_tracks and gen != 3
    tangent = (gen == 3 and use_radial) or (gen != 3 and not use_radial)
    if occupations and show_text and (radial or tangent):
        offset = (line_h if use_two_lines else lane_offset) if radial else None
        trade = _occupation_text(
            occupations, occupation_maximum, show_occupation_count,
            cx=cx, cy=cy, angle=mid_angle, sweep=sweep, inner=inner_r, outer=outer_r,
            portrait_r=med_r_pos, portrait_extent=med_r + (1.6 if highlighted else 0.3),
            name_r=name_r, name_size=effective_name_size, date_r=life_r,
            date_size=effective_date_size if dates_label else 0, radial_offset=offset,
        )
        if trade is not None:
            children.append(trade)

    # Portrait/fallback medallion sized for this ring and angular lane.
    marker_position: tuple[float, float, float] | None = None
    if show_medallion and med_r > 0.5:
        mx, my = _polar(cx, cy, med_r_pos, mid_angle)
        marker_position = (mx, my, med_r + 1.25)
        children.append(SceneCircle(
            cx=mx, cy=my, r=med_r,
            fill=MEDALLION_FILL,
            stroke=MEDALLION_BORDER,
            stroke_width=0.3,
        ))
        if portrait:
            children.append(SceneImage(
                cx=mx,
                cy=my,
                r=portrait_image_r,
                data_uri=portrait,
            ))
        else:
            # Add initials text inside the medallion
            initials = _extract_initials(label)
            if initials:
                children.append(SceneText(
                    x=mx, y=my + med_r * 0.25,
                    content=initials,
                    font_size=med_r * 0.55,
                    fill=TEXT_DARK,
                    anchor="middle",
                ))

    if highlighted:
        if marker_position is None:
            marker_x, marker_y = _polar(
                cx, cy, max(inner_r, outer_r - 1.5), mid_angle
            )
            marker_radius = min(2.0, max(0.9, sweep * 0.04))
        else:
            marker_x, marker_y, marker_radius = marker_position
        children.append(SceneMarker(
            cx=marker_x,
            cy=marker_y,
            radius=marker_radius,
        ))

    return image_r if show_medallion and med_r > 0.5 else None


# ---------------------------------------------------------------------------
# Center couple placement
# ---------------------------------------------------------------------------

_LABEL_FILL = TEXT_DARK
_STATS_FILL = TEXT_GREY
_CENTER_NAME_MIN_SIZE = 5.5


def _center_name_style(content: str, radius: float) -> tuple[float, float]:
    """Return an adaptive font size and the safe center-label width.

    The label sits below the center medallions. Its available width is the
    horizontal chord of the inner white circle at that baseline, minus a
    proportional side margin. Keeping the full label and passing this width
    to the renderer prevents long couples from being clipped at the circle's
    edge while avoiding a fixed-size label that only works for short names.
    """
    baseline_offset = radius * (48.0 / 190.0)
    inner_radius = radius * 0.94
    half_chord = math.sqrt(
        max(0.0, inner_radius**2 - baseline_offset**2)
    )
    max_width = max(1.0, 2.0 * half_chord - radius * 0.12)
    target_size = radius * (23.0 / 190.0)
    natural_at_one = estimate_text_width(content, 1.0)
    if natural_at_one > 0:
        target_size = min(target_size, max_width / natural_at_one)
    return max(_CENTER_NAME_MIN_SIZE, target_size), max_width


def layout_center(
    canvas: ChartCanvas,
    *,
    left_label: str,
    right_label: str | None = None,
    left_dates: str = "",
    right_dates: str = "",
    left_dates_source_ok: bool = False,
    right_dates_source_ok: bool = False,
    marriage_label: str = "",
    marriage_source_ok: bool = False,
    left_portrait: str | None = None,
    right_portrait: str | None = None,
    left_fallback: str = "",
    right_fallback: str = "",
    left_highlighted: bool = False,
    right_highlighted: bool = False,
    show_highlight_markers: bool = False,
    statistics: str | None = None,
) -> SceneNode:
    """Place the center family medallion with labels, portraits and stats.

    The center zone (canvas.center_radius_mm) creates a breathing area
    like the mockup's ivory circle.  The actual medallions are ~35% of
    this zone's radius, placed at the top, with the "&" between them and
    the combined name + stats below.
    """
    cx = canvas.center_cx_mm
    cy = canvas.center_cy_mm
    r = canvas.center_radius_mm  # the full center zone (ivory circle)
    left_highlighted = left_highlighted and show_highlight_markers
    right_highlighted = right_highlighted and show_highlight_markers

    children: list = []

    if right_label is not None:
        # Exact center proportions from the 190 px mockup center circle.
        med_r = r * (52.0 / 190.0)
        offset = r * (64.0 / 190.0)
        left_cx = cx - offset
        right_cx = cx + offset
        med_cy = cy - r * (28.0 / 190.0)

        # Outer ivory circle (the breathing zone)
        children.append(SceneCircle(
            cx=cx, cy=cy, r=r,
            fill="#FAF9F5",
            stroke="#D1CFC5",
            stroke_width=0.3,
        ))

        # Inner white circle (like mockup line 386)
        children.append(SceneCircle(
            cx=cx, cy=cy, r=r * 0.94,
            fill="#FFFFFF",
            stroke="#E3DACC",
            stroke_width=0.8,
        ))

        children.append(SceneCircle(
            cx=left_cx, cy=med_cy, r=med_r,
            fill=MEDALLION_FILL,
            stroke=MEDALLION_BORDER,
            stroke_width=0.4,
        ))
        children.append(SceneCircle(
            cx=right_cx, cy=med_cy, r=med_r,
            fill=MEDALLION_FILL,
            stroke=MEDALLION_BORDER,
            stroke_width=0.4,
        ))

        if left_portrait or left_fallback:
            children.append(SceneImage(
                cx=left_cx, cy=med_cy, r=med_r * 0.92,
                data_uri=left_portrait,
                fallback_text=left_fallback,
            ))
        if right_portrait or right_fallback:
            children.append(SceneImage(
                cx=right_cx, cy=med_cy, r=med_r * 0.92,
                data_uri=right_portrait,
                fallback_text=right_fallback,
            ))

        if left_highlighted:
            children.append(SceneMarker(cx=left_cx, cy=med_cy, radius=med_r + 1.25))
        if right_highlighted:
            children.append(SceneMarker(cx=right_cx, cy=med_cy, radius=med_r + 1.25))

        # "&" symbol between the two medallions (mockup uses clay color)
        children.append(SceneText(
            x=cx, y=med_cy + med_r * 0.20,
            content="&",
            font_size=r * (28.0 / 190.0),
            fill="#D97757",
            anchor="middle",
        ))

        # Combined name below the medallions. Fit against the actual white
        # circle chord instead of using one fixed size for every couple.
        combined = f"{left_label} & {right_label}"
        name_size, name_max_width = _center_name_style(combined, r)
        children.append(SceneText(
            x=cx, y=cy + r * (48.0 / 190.0),
            content=combined,
            font_size=name_size,
            fill=_LABEL_FILL,
            anchor="middle",
            font_weight="500",
            max_width=name_max_width,
        ))

        # One life-span line per partner, aligned beneath the shared name line.
        date_y = cy + r * (72.0 / 190.0)
        date_size = r * (13.0 / 190.0)
        if left_dates:
            children.append(SceneText(
                x=left_cx, y=date_y,
                content=left_dates,
                font_size=date_size,
                fill=SOURCE_OK_DATE_FILL if left_dates_source_ok else TEXT_GREY,
                anchor="middle",
            ))
        if right_dates:
            children.append(SceneText(
                x=right_cx, y=date_y,
                content=right_dates,
                font_size=date_size,
                fill=SOURCE_OK_DATE_FILL if right_dates_source_ok else TEXT_GREY,
                anchor="middle",
            ))
        if marriage_label:
            children.append(SceneText(
                x=cx,
                y=cy + r * (94.0 / 190.0),
                content=marriage_label,
                font_size=r * (11.0 / 190.0),
                fill=SOURCE_OK_DATE_FILL if marriage_source_ok else TEXT_GREY,
                anchor="middle",
                max_width=r * 1.72,
            ))
    else:
        # Single medallion for incomplete couple
        med_r = r * (52.0 / 190.0)
        children.append(SceneCircle(
            cx=cx, cy=cy, r=r,
            fill="#FAF9F5",
            stroke="#D1CFC5",
            stroke_width=0.3,
        ))
        children.append(SceneCircle(
            cx=cx, cy=cy - r * (28.0 / 190.0), r=med_r,
            fill=MEDALLION_FILL,
            stroke=MEDALLION_BORDER,
            stroke_width=0.4,
        ))
        if left_portrait or left_fallback:
            children.append(SceneImage(
                cx=cx,
                cy=cy - r * (28.0 / 190.0),
                r=med_r * 0.92,
                data_uri=left_portrait,
                fallback_text=left_fallback,
            ))
        if left_highlighted:
            children.append(SceneMarker(
                cx=cx,
                cy=cy - r * (28.0 / 190.0),
                radius=med_r + 1.25,
            ))
        name_size, name_max_width = _center_name_style(left_label, r)
        children.append(SceneText(
            x=cx, y=cy + r * (48.0 / 190.0),
            content=left_label,
            font_size=name_size,
            fill=_LABEL_FILL,
            anchor="middle",
            font_weight="500",
            max_width=name_max_width,
        ))
        if left_dates:
            children.append(SceneText(
                x=cx, y=cy + r * (72.0 / 190.0),
                content=left_dates,
                font_size=r * (13.0 / 190.0),
                fill=SOURCE_OK_DATE_FILL if left_dates_source_ok else TEXT_GREY,
                anchor="middle",
            ))
        if marriage_label:
            children.append(SceneText(
                x=cx,
                y=cy + r * (94.0 / 190.0),
                content=marriage_label,
                font_size=r * (11.0 / 190.0),
                fill=SOURCE_OK_DATE_FILL if marriage_source_ok else TEXT_GREY,
                anchor="middle",
                max_width=r * 1.72,
            ))

    if statistics:
        children.append(SceneText(
            x=cx, y=cy + r * 2 + 5,
            content=statistics,
            font_size=r * 0.22,
            fill=_STATS_FILL,
            anchor="middle",
        ))

    return SceneNode(children=tuple(children))


# ---------------------------------------------------------------------------
# Optional decorative blocks
# ---------------------------------------------------------------------------

def layout_titles(
    canvas: ChartCanvas,
    *,
    ancestor_generations: int,
    descendant_generations: int,
) -> SceneNode:
    """Return an empty compatibility node; section titles are omitted."""
    return SceneNode(children=())


def layout_legend(
    canvas: ChartCanvas,
    *,
    show_legend: bool = True,
) -> SceneNode:
    """Place the legend block in the top-left corner."""
    if not show_legend:
        return SceneNode(children=())

    x = canvas.page_width_mm * 0.03
    y = canvas.page_height_mm * 0.05

    items = (
        ("portrait disponible", MEDALLION_BORDER),
        ("initiales si absent", "#D1CFC5"),
        ("vivant masqué", HIDDEN_FILL),
    )

    children: list = [SceneLegend(x=x, y=y, items=items)]
    return SceneNode(children=tuple(children))


def layout_stats(
    canvas: ChartCanvas,
    *,
    person_count: int = 0,
    ancestor_generations: int = 0,
    descendant_generations: int = 0,
    family_id: str = "",
    child_count: int = 0,
    grandchild_count: int = 0,
) -> SceneNode:
    """Place the publication info block in the top-right corner."""
    x = canvas.page_width_mm * 0.82
    y = canvas.page_height_mm * 0.05

    children: list = []
    # Background card
    children.append(SceneRect(
        x=x - 4, y=y - 6,
        width=52.0, height=32.0,
    ))
    # Title line
    children.append(SceneText(
        x=x, y=y,
        content="MODE PUBLICATION",
        font_size=4.0,
        fill=TEXT_GREY,
        anchor="start",
    ))
    # Stats lines
    lines = []
    if person_count:
        lines.append(f"{person_count} personnes")
    if ancestor_generations:
        lines.append(f"{ancestor_generations} générations ↑")
    if descendant_generations:
        lines.append(f"{descendant_generations} générations ↓")

    for i, line in enumerate(lines):
        children.append(SceneText(
            x=x, y=y + 6 + i * 5,
            content=line,
            font_size=3.5,
            fill=TEXT_DARK,
            anchor="start",
        ))

    return SceneNode(children=tuple(children))


# ---------------------------------------------------------------------------
# Descendant branch allocation
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class DescendantBranchAllocation:
    """Angle allocation for one descendant branch."""

    start_angle: float
    sweep_angle: float
    leaf_count: int


@dataclass(frozen=True, slots=True)
class _DescendantAngularBudget:
    """Readable and preferred angular sweep for one rendered cell."""

    minimum_sweep: float
    preferred_sweep: float


@dataclass(frozen=True, slots=True)
class _DescendantUnionAllocation:
    """One contiguous angular block belonging to one recorded union."""

    union_index: int
    children: tuple[DescendantBranch, ...]
    start_angle: float
    sweep_angle: float


def allocate_descendant_branches(
    canvas: ChartCanvas,
    *,
    leaf_counts: list[int],
    start_angle: float,
    total_sweep: float,
    minimum_angle: float = 3.0,
) -> tuple[DescendantBranchAllocation, ...]:
    """Allocate angular sweep to descendant branches.

    Uses weighted allocation proportional to leaf counts, with a minimum
    angle per branch. Results are deterministic for the same inputs.
    """
    n = len(leaf_counts)
    if n == 0:
        return ()

    total_leaves = sum(leaf_counts)
    # Reserve minimum angle for each branch, distribute the rest proportionally
    reserved = minimum_angle * n
    remaining = total_sweep - reserved
    if remaining < 0:
        remaining = 0

    allocations: list[DescendantBranchAllocation] = []
    angle = start_angle
    for i, count in enumerate(leaf_counts):
        if total_leaves > 0 and remaining > 0:
            proportional = remaining * count / total_leaves
        else:
            proportional = 0
        sweep = minimum_angle + proportional
        allocations.append(DescendantBranchAllocation(
            start_angle=angle,
            sweep_angle=sweep,
            leaf_count=count,
        ))
        angle += sweep

    # Normalise to ensure exact total sweep
    current_total = sum(a.sweep_angle for a in allocations)
    if current_total > 0 and abs(current_total - total_sweep) > 0.001:
        factor = total_sweep / current_total
        adjusted = []
        angle = start_angle
        for a in allocations:
            adjusted_sweep = a.sweep_angle * factor
            adjusted.append(DescendantBranchAllocation(
                start_angle=angle,
                sweep_angle=adjusted_sweep,
                leaf_count=a.leaf_count,
            ))
            angle += adjusted_sweep
        return tuple(adjusted)

    return tuple(allocations)


def _allocate_publication_branches(
    child_counts: list[int],
    *,
    start_angle: float,
    total_sweep: float,
    base_angle: float = 18.0,
) -> tuple[DescendantBranchAllocation, ...]:
    """Allocate first-generation branches with the reference mockup formula.

    Every child receives a readable base sector. Only grandchildren beyond the
    first two widen the branch, preventing childless branches from collapsing
    to the tiny slivers produced by pure leaf-proportional allocation.
    """
    if not child_counts:
        return ()

    base = min(base_angle, total_sweep / len(child_counts))
    extras = [max(0, count - 2) for count in child_counts]
    extra_total = sum(extras)
    remaining = max(0.0, total_sweep - base * len(child_counts))
    if extra_total:
        widths = [base + remaining * extra / extra_total for extra in extras]
    else:
        widths = [total_sweep / len(child_counts)] * len(child_counts)

    angle = start_angle
    allocations: list[DescendantBranchAllocation] = []
    for count, width in zip(child_counts, widths):
        allocations.append(DescendantBranchAllocation(angle, width, count))
        angle += width
    return tuple(allocations)


# ---------------------------------------------------------------------------
# Descendant node placement
# ---------------------------------------------------------------------------

_DESC_MEDALLION_R_FACTOR = 0.7  # relative to center radius


def layout_descendant_node(
    canvas: ChartCanvas,
    *,
    child_label: str,
    spouse_label: str | None = None,
    additional_spouses: tuple[str, ...] = (),
    child_portrait: str | None = None,
    spouse_portrait: str | None = None,
    child_fallback: str = "",
    spouse_fallback: str = "",
    child_highlighted: bool = False,
    spouse_highlighted: bool = False,
    cx: float | None = None,
    cy: float | None = None,
    r: float | None = None,
) -> SceneNode:
    """Place a descendant with optional spouse(s) as twin medallions.

    For multiple unions, additional spouse medallions are placed
    horizontally next to the primary spouse.
    """
    _cx = cx if cx is not None else canvas.center_cx_mm
    _cy = cy if cy is not None else canvas.center_cy_mm + canvas.center_radius_mm * 2
    _r = r if r is not None else canvas.center_radius_mm * _DESC_MEDALLION_R_FACTOR

    children: list = []

    all_spouses: list[str | None] = []
    if spouse_label is not None:
        all_spouses.append(spouse_label)
    all_spouses.extend(additional_spouses)

    n_medallions = 1 + len(all_spouses)  # child + spouses
    spacing = _r * 1.2
    total_width = (n_medallions - 1) * spacing
    start_x = _cx - total_width / 2

    # Child medallion (always first, leftmost)
    child_cx = start_x
    children.append(SceneCircle(
        cx=child_cx, cy=_cy, r=_r,
        fill=MEDALLION_FILL,
        stroke=MEDALLION_BORDER,
        stroke_width=0.5,
    ))
    if child_portrait or child_fallback:
        children.append(SceneImage(
            cx=child_cx, cy=_cy, r=_r * 0.8,
            data_uri=child_portrait,
            fallback_text=child_fallback,
        ))
    if child_highlighted:
        children.append(SceneMarker(cx=child_cx, cy=_cy, radius=_r + 1.25))
    children.append(SceneText(
        x=child_cx, y=_cy + _r + 2,
        content=child_label,
        font_size=_r * 0.28,
        fill=_LABEL_FILL,
        anchor="middle",
    ))

    # Spouse medallions
    for i, sp_label in enumerate(all_spouses):
        sp_cx = start_x + (i + 1) * spacing
        children.append(SceneCircle(
            cx=sp_cx, cy=_cy, r=_r,
            fill=MEDALLION_FILL,
            stroke=MEDALLION_BORDER,
            stroke_width=0.5,
        ))
        # Only primary spouse gets portrait/fallback
        sp_data = spouse_portrait if i == 0 else None
        sp_fb = spouse_fallback if i == 0 else ""
        if sp_data or sp_fb:
            children.append(SceneImage(
                cx=sp_cx, cy=_cy, r=_r * 0.8,
                data_uri=sp_data,
                fallback_text=sp_fb,
            ))
        if spouse_highlighted and i == 0:
            children.append(SceneMarker(cx=sp_cx, cy=_cy, radius=_r + 1.25))
        children.append(SceneText(
            x=sp_cx, y=_cy + _r + 2,
            content=sp_label,
            font_size=_r * 0.28,
            fill=_LABEL_FILL,
            anchor="middle",
        ))

    return SceneNode(children=tuple(children))


def _descendant_first_generation_text_demand(
    branch: DescendantBranch,
    *,
    name_lookup,
    shortener,
    inner_radius: float,
    outer_radius: float,
) -> float:
    """Measure the GEN1 sweep required by its longest displayed identity.

    The direct-child text is laid on an arc.  Convert the widest label at the
    accepted GEN1 target size into an angular demand at the text lane radius,
    including the renderer's one-degree safety margin and two millimetres of
    side clearance.  This replaces a fixed sector floor without changing the
    typography when a sector can afford the target size.
    """
    labels: list[str] = []
    person_handle = branch.person.handle if branch.person else None
    if person_handle:
        labels.append(name_lookup(person_handle))
    for union in branch.unions:
        if union.spouse_handle:
            labels.append(name_lookup(union.spouse_handle))
    if shortener is not None:
        shortened: list[str] = []
        for label in labels:
            if not label:
                continue
            try:
                label = shortener(label, 1)
            except Exception:
                pass
            shortened.append(label)
        labels = shortened
    labels = [label for label in labels if label]
    if not labels:
        return _DESC_MIN_SWEEP_BY_GENERATION[1]

    ring_width = max(outer_radius - inner_radius, 0.0)
    text_radius = max(inner_radius + 1.0, inner_radius + ring_width * 0.72)
    longest_width = max(
        estimate_text_width(label, _DESCENDANT_DENSE_FIRST_GEN_TARGET_MM)
        for label in labels
    )
    required_arc = longest_width + 2.0
    measured_sweep = math.degrees(required_arc / text_radius) + 1.0
    return max(measured_sweep, 0.1)




def _descendant_first_generation_union_text_demands(
    branch: DescendantBranch,
    *,
    name_lookup,
    shortener,
    inner_radius: float,
    outer_radius: float,
    combined_couple_labels: bool = False,
) -> tuple[float, ...]:
    """Return one measured GEN1 demand for each displayed union cell."""
    ring_width = max(outer_radius - inner_radius, 0.0)
    text_radius = max(inner_radius + 1.0, inner_radius + ring_width * 0.72)

    def demand_for(labels: list[str]) -> float:
        cleaned: list[str] = []
        for label in labels:
            if not label:
                continue
            if shortener is not None:
                try:
                    label = shortener(label, 1)
                except Exception:
                    pass
            cleaned.append(label)
        if not cleaned:
            return _DESC_MIN_SWEEP_BY_GENERATION[1]
        longest_width = max(
            estimate_text_width(label, _DESCENDANT_DENSE_FIRST_GEN_TARGET_MM)
            for label in cleaned
        )
        return max(
            math.degrees((longest_width + 2.0) / text_radius) + 1.0,
            0.1,
        )

    person_label = (
        name_lookup(branch.person.handle)
        if branch.person
        else ""
    )
    if not branch.unions:
        return (demand_for([person_label]),)
    demands = []
    for union in branch.unions:
        spouse_label = (
            name_lookup(union.spouse_handle)
            if union.spouse_handle
            else ""
        )
        demands.append(
            demand_for(
                [f"{person_label} × {spouse_label}"]
                if combined_couple_labels and person_label and spouse_label
                else [person_label, spouse_label]
            )
        )
    return tuple(demands)



_DESC_START_ANGLE = 96.0  # mockup: 6° waist gap on the right
_DESC_TOTAL_SWEEP = 168.0  # descendants end at 264°, leaving 6° on the left

# Minimum useful angular slot per descendant generation. Allocation is driven
# by the most demanding visible depth rather than immediate child count, so a
# branch with few children but many deep descendants receives enough room.
_DESC_MIN_SWEEP_BY_GENERATION = {
    1: 21.0,
    2: 5.25,
    3: 2.1,
    # Issue #105: a G4 couple needs the same minimum angular reservation as
    # G3 to keep a two-rail name from touching the neighbouring separator.
    4: 2.1,
    5: 1.2,
}


def _descendant_angular_budget_profile(
    ring_bounds: tuple[tuple[float, float], ...],
) -> dict[int, tuple[_DescendantAngularBudget, _DescendantAngularBudget]]:
    """Return geometry-derived (singleton, couple) budgets for every ring.

    Intermediate labels run radially, so their angular footprint is the glyph
    box crossing the sector.  The inverse below mirrors the renderer's usable
    arc calculation: a 0.25-degree separator margin and one millimetre of side
    clearance.  A singleton consumes one glyph box; a couple consumes two rail
    offsets plus one glyph box.  This lets sparse one-rail branches yield angle
    to two-rail couples instead of assigning both a generation-wide constant.
    """
    profile: dict[int, tuple[_DescendantAngularBudget, _DescendantAngularBudget]] = {}
    for depth, (ring_inner, ring_outer) in enumerate(ring_bounds, 1):
        if depth == 1:
            continue
        text_radius = max((ring_inner + ring_outer) / 2.0, 1.0)
        minimum_size = 3.2 if depth == 2 else _DESCENDANT_NAME_FLOOR_MM
        preferred_size = _descendant_name_target(depth)

        def required_sweep(em: float, font_size: float) -> float:
            required_arc = em * font_size + 1.0
            return 0.25 + math.degrees(required_arc / text_radius)

        profile[depth] = (
            _DescendantAngularBudget(
                minimum_sweep=required_sweep(
                    _COUPLE_GLYPH_BOX_EM, minimum_size
                ),
                preferred_sweep=required_sweep(
                    _COUPLE_GLYPH_BOX_EM, preferred_size
                ),
            ),
            _DescendantAngularBudget(
                minimum_sweep=required_sweep(
                    _COUPLE_TANGENTIAL_EM, minimum_size
                ),
                preferred_sweep=required_sweep(
                    _COUPLE_TANGENTIAL_EM, preferred_size
                ),
            ),
        )
    return profile


# Below this radius a circle is perceived as a dot rather than a medallion on
# large-format output. Narrow sectors degrade to text-only instead of shrinking
# every medallion in the generation to an unreadable common minimum.
_MIN_INITIALS_MEDALLION_RADIUS_MM = 3.2
# A direct-child ring narrower than this cannot satisfy the adaptive dense
# medallion target while retaining its text lane. Keep it as a last-resort
# donor floor when widening the grandchild ring.
_DESCENDANT_DIRECT_MEDALLION_MIN_RING_WIDTH_MM = (
    2 * _MIN_INITIALS_MEDALLION_RADIUS_MM + _MEDALLION_EDGE_CLEARANCE_MM
) / (1.0 - _MEDALLION_TEXT_RESERVE_RATIO)
# Continuation marker: three small circles on the branch's outward ray.
_DESCENDANT_CONTINUATION_DOT_RADIUS_MM = 0.55
_DESCENDANT_CONTINUATION_DOT_OFFSET_MM = 2.0
# Keep the marker sequence within the title gap while retaining a visible
# radial separation between the three dots.
_DESCENDANT_CONTINUATION_DOT_SPACING_MM = 1.75


def _count_leaves(branch: DescendantBranch) -> int:
    """Count the total leaf nodes in a descendant branch tree."""
    if not branch.children:
        return 1
    return sum(_count_leaves(child) for child in branch.children)


def _descendant_generation_counts(branch: DescendantBranch) -> dict[int, int]:
    """Count visible nodes by absolute generation inside one branch."""
    counts: dict[int, int] = {}

    def _visit(node: DescendantBranch) -> None:
        counts[node.generation] = counts.get(node.generation, 0) + 1
        for child in node.children:
            _visit(child)

    _visit(branch)
    return counts


def _descendant_angle_demand(
    branch: DescendantBranch,
    *,
    text_demands: dict[str, float] | None = None,
    angular_budgets: dict[
        int, tuple[_DescendantAngularBudget, _DescendantAngularBudget]
    ] | None = None,
) -> float:
    """Return the branch sweep needed by its visible generations and cells.

    ``text_demands`` is populated only for the direct-child crown.  Keeping it
    optional preserves the low-level allocator's historical contract while the
    report can replace the fixed GEN1 floor with a measured label demand.
    Geometry-aware callers pass ``angular_budgets`` so one-rail singleton cells
    no longer inherit the same preferred sweep as two-rail couples.
    """
    if angular_budgets is not None:
        return _descendant_branch_angular_budget(
            branch,
            angular_budgets=angular_budgets,
            text_demands=text_demands,
        ).preferred_sweep
    demand = 0.0
    for generation, count in _descendant_generation_counts(branch).items():
        slot = _DESC_MIN_SWEEP_BY_GENERATION.get(generation, 1.2)
        if generation == 1 and text_demands is not None:
            slot = text_demands.get(branch.position_id, slot)
        demand = max(demand, count * slot)
    # Propagate the deepest group demand through unsplit ancestors as well.
    # Without this, a zero/one-union branch can receive enough room for its
    # own ring while starving a multi-union descendant in the next ring.
    groups = list(_children_grouped_by_union(branch))
    if branch.unions and len(groups) < len(branch.unions):
        groups.extend(() for _ in range(len(branch.unions) - len(groups)))
    if len(branch.unions) > 1:
        # A multi-union branch is split into one contiguous cell per union
        # after the branch-level sweep is allocated. The ring and cell demands
        # are competing lower bounds, not additive widths: reserve whichever
        # is larger, otherwise the outer allocator over-weights this branch.
        cell_floor = _DESC_MIN_SWEEP_BY_GENERATION.get(branch.generation, 1.2)
        demand = max(
            demand,
            sum(
                max(_descendant_group_angle_demand(group), cell_floor)
                for group in groups[: len(branch.unions)]
            ),
        )
    elif branch.children:
        child_group = groups[0] if groups else branch.children
        demand = max(demand, _descendant_group_angle_demand(child_group))
    if (
        text_demands is not None
        and branch.generation == 1
        and branch.position_id in text_demands
    ):
        return demand
    return max(demand, _DESC_MIN_SWEEP_BY_GENERATION.get(branch.generation, 1.2))


def _children_grouped_by_union(
    branch: DescendantBranch,
) -> tuple[tuple[DescendantBranch, ...], ...]:
    """Return descendant children grouped by their recorded union.

    New extraction results carry the grouping explicitly. The fallback keeps
    older hand-built graph fixtures usable by matching the recorded child
    handles in each ``UnionBranch`` rather than assigning every child to the
    first union.
    """
    if branch.children_by_union:
        return branch.children_by_union
    if not branch.children:
        return tuple(() for _union in branch.unions)
    if not branch.unions:
        return (branch.children,)

    remaining = list(branch.children)
    groups: list[tuple[DescendantBranch, ...]] = []
    for union in branch.unions:
        group: list[DescendantBranch] = []
        for child_handle in union.child_handles:
            match_index = next(
                (
                    index
                    for index, child in enumerate(remaining)
                    if child.person.handle == child_handle
                ),
                None,
            )
            if match_index is not None:
                group.append(remaining.pop(match_index))
        groups.append(tuple(group))

    # Do not silently drop children from legacy fixtures whose union metadata
    # is incomplete. They remain visible under the final recorded union.
    if remaining:
        if groups:
            groups[-1] = groups[-1] + tuple(remaining)
        else:
            groups.append(tuple(remaining))
    return tuple(groups)


def _descendant_branch_angular_budget(
    branch: DescendantBranch,
    *,
    angular_budgets: dict[
        int, tuple[_DescendantAngularBudget, _DescendantAngularBudget]
    ],
    text_demands: dict[str, float] | None = None,
    union_text_demands: dict[str, tuple[float, ...]] | None = None,
) -> _DescendantAngularBudget:
    """Fold presentation and child budgets through the union hierarchy."""
    groups = list(_children_grouped_by_union(branch))
    if branch.unions:
        if len(groups) < len(branch.unions):
            groups.extend(() for _ in range(len(branch.unions) - len(groups)))
        cells = [
            (union, groups[index])
            for index, union in enumerate(branch.unions)
        ]
    else:
        cells = [(None, branch.children)]

    child_budgets = [
        _DescendantAngularBudget(
            minimum_sweep=sum(
                _descendant_branch_angular_budget(
                    child,
                    angular_budgets=angular_budgets,
                ).minimum_sweep
                for child in children
            ),
            preferred_sweep=sum(
                _descendant_branch_angular_budget(
                    child,
                    angular_budgets=angular_budgets,
                ).preferred_sweep
                for child in children
            ),
        )
        for _union, children in cells
    ]

    if (
        branch.generation == 1
        and union_text_demands is not None
        and branch.position_id in union_text_demands
    ):
        per_union = union_text_demands[branch.position_id]
        minimum = sum(
            max(
                per_union[index] if index < len(per_union) else 0.0,
                child_budget.minimum_sweep,
            )
            for index, child_budget in enumerate(child_budgets)
        )
        preferred = sum(
            max(
                per_union[index] if index < len(per_union) else 0.0,
                child_budget.preferred_sweep,
            )
            for index, child_budget in enumerate(child_budgets)
        )
        return _DescendantAngularBudget(minimum, preferred)

    if (
        branch.generation == 1
        and text_demands is not None
        and branch.position_id in text_demands
    ):
        own = text_demands[branch.position_id]
        return _DescendantAngularBudget(
            minimum_sweep=max(own, sum(b.minimum_sweep for b in child_budgets)),
            preferred_sweep=max(own, sum(b.preferred_sweep for b in child_budgets)),
        )

    single_budget, couple_budget = angular_budgets.get(
        branch.generation,
        (
            _DescendantAngularBudget(
                _DESC_MIN_SWEEP_BY_GENERATION.get(branch.generation, 1.2),
                _DESC_MIN_SWEEP_BY_GENERATION.get(branch.generation, 1.2),
            ),
        ) * 2,
    )
    minimum = 0.0
    preferred = 0.0
    for (union, _children), child_budget in zip(cells, child_budgets):
        own_budget = (
            couple_budget
            if union is not None and union.spouse_handle
            else single_budget
        )
        minimum += max(own_budget.minimum_sweep, child_budget.minimum_sweep)
        preferred += max(own_budget.preferred_sweep, child_budget.preferred_sweep)
    return _DescendantAngularBudget(minimum, preferred)


def _descendant_branch_protected_couple_minimum(
    branch: DescendantBranch,
    *,
    angular_budgets: dict[
        int, tuple[_DescendantAngularBudget, _DescendantAngularBudget]
    ],
) -> float:
    """Return the Gen3+ couple minima that survive an overflow squeeze."""
    groups = list(_children_grouped_by_union(branch))
    if branch.unions:
        if len(groups) < len(branch.unions):
            groups.extend(() for _ in range(len(branch.unions) - len(groups)))
        cells = [
            (union, groups[index])
            for index, union in enumerate(branch.unions)
        ]
    else:
        cells = [(None, branch.children)]

    couple_minimum = angular_budgets.get(
        branch.generation,
        (
            _DescendantAngularBudget(0.0, 0.0),
            _DescendantAngularBudget(0.0, 0.0),
        ),
    )[1].minimum_sweep
    protected = 0.0
    for union, children in cells:
        child_minimum = sum(
            _descendant_branch_protected_couple_minimum(
                child,
                angular_budgets=angular_budgets,
            )
            for child in children
        )
        own_minimum = (
            couple_minimum
            if (
                branch.generation >= 3
                and union is not None
                and union.spouse_handle
            )
            else 0.0
        )
        protected += max(own_minimum, child_minimum)
    return protected


def _allocate_angular_budgets(
    budgets: list[_DescendantAngularBudget],
    total_sweep: float,
    *,
    protected_minima: list[float] | None = None,
) -> list[float]:
    """Fill minima first, then preferred deficits, then residual demand."""
    if not budgets:
        return []
    minimum_total = sum(b.minimum_sweep for b in budgets)
    preferred_total = sum(b.preferred_sweep for b in budgets)
    if minimum_total > total_sweep:
        if protected_minima is not None:
            protected_total = sum(protected_minima)
            if protected_total <= total_sweep:
                deficits = [
                    max(0.0, budget.minimum_sweep - protected)
                    for budget, protected in zip(budgets, protected_minima)
                ]
                deficit_total = sum(deficits)
                remaining = total_sweep - protected_total
                if deficit_total > 0.0:
                    return [
                        protected + remaining * deficit / deficit_total
                        for protected, deficit in zip(protected_minima, deficits)
                    ]
        weights = [b.preferred_sweep for b in budgets]
        weight_total = sum(weights)
        if weight_total <= 0.0:
            return [total_sweep / len(budgets)] * len(budgets)
        return [total_sweep * weight / weight_total for weight in weights]

    widths = [b.minimum_sweep for b in budgets]
    remaining = total_sweep - minimum_total
    deficits = [
        max(0.0, b.preferred_sweep - b.minimum_sweep)
        for b in budgets
    ]
    deficit_total = sum(deficits)
    if remaining <= deficit_total and deficit_total > 0.0:
        return [
            width + remaining * deficit / deficit_total
            for width, deficit in zip(widths, deficits)
        ]

    widths = [b.preferred_sweep for b in budgets]
    remaining = total_sweep - preferred_total
    if remaining <= 0.0:
        return widths
    if preferred_total <= 0.0:
        return [width + remaining / len(widths) for width in widths]
    return [
        width + remaining * budget.preferred_sweep / preferred_total
        for width, budget in zip(widths, budgets)
    ]


def _descendant_group_angle_demand(
    children: tuple[DescendantBranch, ...],
) -> float:
    """Return one union's demand, including nested split-cell demands."""
    counts: dict[int, int] = {}
    for child in children:
        for generation, count in _descendant_generation_counts(child).items():
            counts[generation] = counts.get(generation, 0) + count
    generation_demand = max(
        (
            count * _DESC_MIN_SWEEP_BY_GENERATION.get(generation, 1.2)
            for generation, count in counts.items()
        ),
        default=1.2,
    )
    nested_demand = sum(_descendant_angle_demand(child) for child in children)
    return max(generation_demand, nested_demand)


def _allocate_descendant_union_groups(
    branch: DescendantBranch,
    *,
    start_angle: float,
    total_sweep: float,
    include_empty: bool = False,
    reverse_display: bool = False,
    text_demands: tuple[float, ...] | None = None,
    angular_budgets: dict[
        int, tuple[_DescendantAngularBudget, _DescendantAngularBudget]
    ] | None = None,
) -> tuple[_DescendantUnionAllocation, ...]:
    """Allocate one contiguous angular block per recorded union.

    The same allocations are used for the first-generation marriage cells and
    for their child sectors. Keeping one interval per union is essential: if
    those two passes use different demand models, a marriage cell can straddle
    the children of another marriage and the chart looks like one shared box.

    ``include_empty`` is used by the first-generation cell pass so a recorded
    marriage without visible children still receives its own block. Child
    placement also enables it, preserving the radial alignment while leaving
    the block empty in later rings.

    ``reverse_display`` reverses the union blocks without changing their
    original ``union_index`` values, so source associations remain intact while
    the oldest union is displayed on the left.
    """
    groups = list(_children_grouped_by_union(branch))
    if branch.unions:
        if len(groups) < len(branch.unions):
            groups.extend(() for _ in range(len(branch.unions) - len(groups)))
        indexed_groups = list(enumerate(groups[: len(branch.unions)]))
        if not include_empty:
            indexed_groups = [
                (union_index, group)
                for union_index, group in indexed_groups
                if group
            ]
    elif branch.children:
        indexed_groups = [(-1, branch.children)]
    else:
        return ()

    if not indexed_groups:
        return ()
    if reverse_display:
        indexed_groups.reverse()

    if angular_budgets is not None:
        single_budget, couple_budget = angular_budgets.get(
            branch.generation,
            (
                _DescendantAngularBudget(
                    _DESC_MIN_SWEEP_BY_GENERATION.get(branch.generation, 1.2),
                    _DESC_MIN_SWEEP_BY_GENERATION.get(branch.generation, 1.2),
                ),
            ) * 2,
        )
        budgets: list[_DescendantAngularBudget] = []
        protected_minima: list[float] = []
        for union_index, group in indexed_groups:
            child_budgets = [
                _descendant_branch_angular_budget(
                    child,
                    angular_budgets=angular_budgets,
                )
                for child in group
            ]
            children_minimum = sum(b.minimum_sweep for b in child_budgets)
            children_preferred = sum(b.preferred_sweep for b in child_budgets)
            if (
                text_demands is not None
                and 0 <= union_index < len(text_demands)
            ):
                own_budget = _DescendantAngularBudget(
                    text_demands[union_index], text_demands[union_index]
                )
            else:
                union = (
                    branch.unions[union_index]
                    if 0 <= union_index < len(branch.unions)
                    else None
                )
                own_budget = (
                    couple_budget
                    if union is not None and union.spouse_handle
                    else single_budget
                )
            budgets.append(_DescendantAngularBudget(
                minimum_sweep=max(own_budget.minimum_sweep, children_minimum),
                preferred_sweep=max(own_budget.preferred_sweep, children_preferred),
            ))
            protected_children = sum(
                _descendant_branch_protected_couple_minimum(
                    child,
                    angular_budgets=angular_budgets,
                )
                for child in group
            )
            union = (
                branch.unions[union_index]
                if 0 <= union_index < len(branch.unions)
                else None
            )
            protected_own = (
                couple_budget.minimum_sweep
                if (
                    branch.generation >= 3
                    and union is not None
                    and union.spouse_handle
                )
                else 0.0
            )
            protected_minima.append(max(protected_own, protected_children))
        widths = _allocate_angular_budgets(
            budgets,
            total_sweep,
            protected_minima=protected_minima,
        )
    else:
        widths = None

    if widths is None:
        demands = []
        for _union_index, group in indexed_groups:
            demand = _descendant_group_angle_demand(group) if group else 0.0
            if (
                text_demands is not None
                and 0 <= _union_index < len(text_demands)
            ):
                demand = max(demand, text_demands[_union_index])
            if len(branch.unions) > 1:
                # A sparse/empty union still needs enough angular room for its
                # first-generation couple label. All later child sectors inherit
                # this same floor so their radial boundaries remain aligned.
                demand = max(
                    demand,
                    _DESC_MIN_SWEEP_BY_GENERATION.get(branch.generation, 1.2),
                )
            demands.append(demand or 1.2)
        total_demand = sum(demands) or float(len(indexed_groups))
        # A demand floor is an absolute angular requirement, not a weight. The old
        # proportional pass scaled `_DESC_MIN_SWEEP_BY_GENERATION` away when one
        # union had many descendants: a G3 couple floor of 2.1° became 0.57° in the
        # reporter's chart. Grant every couple cell its final floor first whenever
        # the parent sweep can afford the set, then distribute only the demand
        # surplus. If the parent cannot afford all floors, retain every cell and
        # fall back to proportional packing; the renderer can then omit a couple
        # label whose own cell is physically too narrow (see the render guard).
        if len(branch.unions) > 1:
            floors = [
                min(
                    _DESC_MIN_SWEEP_BY_GENERATION.get(branch.generation, 1.2),
                    total_sweep,
                )
                for _union_index, _group in indexed_groups
            ]
            if sum(floors) <= total_sweep:
                extras = [
                    max(0.0, demand - floor)
                    for demand, floor in zip(demands, floors)
                ]
                extra_total = sum(extras)
                if extra_total > 0.0:
                    remaining = total_sweep - sum(floors)
                    widths = [
                        floor + remaining * extra / extra_total
                        for floor, extra in zip(floors, extras)
                    ]
                else:
                    widths = [total_sweep / len(indexed_groups)] * len(indexed_groups)
            else:
                widths = [total_sweep * demand / total_demand for demand in demands]
        else:
            widths = [total_sweep * demand / total_demand for demand in demands]
    allocations: list[_DescendantUnionAllocation] = []
    angle = start_angle
    for group_index, ((union_index, group), width) in enumerate(
        zip(indexed_groups, widths)
    ):
        if group_index == len(indexed_groups) - 1:
            width = start_angle + total_sweep - angle
        allocations.append(
            _DescendantUnionAllocation(
                union_index,
                tuple(group),
                angle,
                width,
            )
        )
        angle += width
    return tuple(allocations)


def _allocate_descendant_union_cells(
    branch: DescendantBranch,
    *,
    start_angle: float,
    total_sweep: float,
    reverse_display: bool = False,
    text_demands: tuple[float, ...] | None = None,
    angular_budgets: dict[
        int, tuple[_DescendantAngularBudget, _DescendantAngularBudget]
    ] | None = None,
) -> tuple[_DescendantUnionAllocation, ...]:
    """Allocate one cell per recorded union at any descendant depth.

    Unlike child-sector allocation, a marriage with no visible children still
    needs a cell. This keeps each generation's person/spouse presentation
    one-to-one with the recorded unions. The child allocations deliberately
    reuse these exact intervals so every union is a continuous radial cell.

    ``reverse_display`` keeps those intervals aligned with the visual union
    order while retaining each cell's source ``union_index``.
    """
    if len(branch.unions) <= 1:
        return _allocate_descendant_union_groups(
            branch,
            start_angle=start_angle,
            total_sweep=total_sweep,
            reverse_display=reverse_display,
            text_demands=text_demands,
            angular_budgets=angular_budgets,
        )
    return _allocate_descendant_union_groups(
        branch,
        start_angle=start_angle,
        total_sweep=total_sweep,
        include_empty=True,
        reverse_display=reverse_display,
        text_demands=text_demands,
        angular_budgets=angular_budgets,
    )


def _allocate_descendant_children(
    branch: DescendantBranch,
    *,
    start_angle: float,
    total_sweep: float,
) -> tuple[DescendantBranchAllocation, ...]:
    """Allocate children in contiguous angular blocks per union.

    Each union receives a block sized from the demand of its own children;
    children from different spouses therefore cannot interleave in the same
    descendant sector.
    """
    allocations: list[DescendantBranchAllocation] = []
    for group in _allocate_descendant_union_groups(
        branch,
        start_angle=start_angle,
        total_sweep=total_sweep,
        include_empty=True,
    ):
        allocations.extend(
            _allocate_descendant_branches_by_demand(
                group.children,
                start_angle=group.start_angle,
                total_sweep=group.sweep_angle,
            )
        )
    return tuple(allocations)


def _allocate_descendant_branches_by_demand(
    branches: tuple[DescendantBranch, ...],
    *,
    start_angle: float,
    total_sweep: float,
    text_demands: dict[str, float] | None = None,
    union_text_demands: dict[str, tuple[float, ...]] | None = None,
    angular_budgets: dict[
        int, tuple[_DescendantAngularBudget, _DescendantAngularBudget]
    ] | None = None,
) -> tuple[DescendantBranchAllocation, ...]:
    """Allocate siblings by deepest-generation demand with a hard minimum.

    Every branch keeps at least its generation's minimum useful sweep
    (``_DESC_MIN_SWEEP_BY_GENERATION``) whenever the fan can afford it: the
    floors are granted first and the remaining sweep is distributed over the
    demand surplus. Without this, one sparse branch shrinks to a sliver and
    drags the whole generation's shared font size down with it, because the
    generation-wide size is the minimum measured across all sectors
    (issue #60). Only when the summed floors overflow the fan itself does
    allocation degrade to the old pure-proportional squeeze, keeping the fan
    shape intact at the cost of uniform shrinking.
    """
    if not branches:
        return ()
    if angular_budgets is not None:
        budgets = [
            _descendant_branch_angular_budget(
                branch,
                angular_budgets=angular_budgets,
                text_demands=text_demands,
                union_text_demands=union_text_demands,
            )
            for branch in branches
        ]
        protected_minima = [
            _descendant_branch_protected_couple_minimum(
                branch,
                angular_budgets=angular_budgets,
            )
            for branch in branches
        ]
        widths = _allocate_angular_budgets(
            budgets,
            total_sweep,
            protected_minima=protected_minima,
        )
        allocations: list[DescendantBranchAllocation] = []
        angle = start_angle
        for index, (branch, width) in enumerate(zip(branches, widths)):
            if index == len(branches) - 1:
                width = start_angle + total_sweep - angle
            allocations.append(DescendantBranchAllocation(
                start_angle=angle,
                sweep_angle=width,
                leaf_count=_count_leaves(branch),
            ))
            angle += width
        return tuple(allocations)
    demands = [
        _descendant_angle_demand(branch, text_demands=text_demands)
        for branch in branches
    ]
    total_demand = sum(demands)
    if total_demand <= 0:
        demands = [1.0] * len(branches)
        total_demand = float(len(branches))

    # Issue #100: Gen3+ couples have priority over singleton cells. A couple
    # needs the generation floor to keep two names on readable rails; a
    # singleton may use a narrower cell and fall back to a compact name/date
    # presentation. Preserve the historical floors whenever the complete fan
    # can afford them, but do not sacrifice a couple to oversized singleton
    # floors when the fan is dense.
    floors = [
        min(
            (
                text_demands.get(branch.position_id, _DESC_MIN_SWEEP_BY_GENERATION[1])
                if branch.generation == 1 and text_demands is not None
                else _DESC_MIN_SWEEP_BY_GENERATION.get(branch.generation, 1.2)
            ),
            total_sweep,
        )
        for branch in branches
    ]
    couple_cell_counts = [
        sum(1 for union in branch.unions if union.spouse_handle)
        if branch.generation >= 3
        else 0
        for branch in branches
    ]
    for index, branch in enumerate(branches):
        if couple_cell_counts[index]:
            # A multi-union branch is subdivided again by
            # `_allocate_descendant_union_cells`; reserve one couple floor per
            # spouse cell and retain any deeper demand surplus at branch level.
            couple_floor = floors[index] * couple_cell_counts[index]
            floors[index] = min(
                total_sweep,
                max(couple_floor, demands[index]),
            )
    couple_priority = [count > 0 for count in couple_cell_counts]
    priority_total = sum(
        floor for floor, is_priority in zip(floors, couple_priority) if is_priority
    )
    if priority_total >= total_sweep:
        # The couple floor is infeasible if it consumes the whole sector: keep
        # every sibling represented with a positive proportional share rather
        # than assigning zero width to singleton branches.
        widths = [total_sweep * demand / total_demand for demand in demands]
    elif sum(floors) <= total_sweep:
        extras = [
            max(0.0, demand - floor)
            for demand, floor in zip(demands, floors)
        ]
        extra_total = sum(extras)
        if extra_total > 0:
            remaining = total_sweep - sum(floors)
            widths = [
                floor + remaining * extra / extra_total
                for floor, extra in zip(floors, extras)
            ]
        else:
            # Keep promoted floors (which may be unequal because a branch has
            # several couple cells), then distribute only the unallocated
            # remainder. Text-driven GEN1 demands retain their proportion here;
            # equal redistribution would erase the measured difference whenever
            # both labels fit below the total fan sweep.
            remaining = total_sweep - sum(floors)
            if text_demands is not None:
                weight_total = sum(demands)
                weights = [
                    remaining * demand / weight_total
                    for demand in demands
                ] if weight_total > 0.0 else [
                    remaining / len(branches)
                ] * len(branches)
            else:
                weights = [remaining / len(branches)] * len(branches)
            widths = [
                floor + extra
                for floor, extra in zip(floors, weights)
            ]
    else:
        # Only singleton floors are negotiable in this dense case. Reserve the
        # couple slots, then distribute what remains among singleton branches.
        widths = [0.0] * len(branches)
        remaining = total_sweep - priority_total
        singleton_indices = [
            index for index, is_priority in enumerate(couple_priority)
            if not is_priority
        ]
        singleton_demand = sum(demands[index] for index in singleton_indices)
        for index, is_priority in enumerate(couple_priority):
            if is_priority:
                widths[index] = floors[index]
        if singleton_indices and singleton_demand > 0.0:
            for index in singleton_indices:
                widths[index] = remaining * demands[index] / singleton_demand
        elif singleton_indices:
            share = remaining / len(singleton_indices)
            for index in singleton_indices:
                widths[index] = share

    allocations: list[DescendantBranchAllocation] = []
    angle = start_angle
    for index, (branch, width) in enumerate(zip(branches, widths)):
        if index == len(branches) - 1:
            # Absorb any float remainder so the fan always sums exactly.
            width = start_angle + total_sweep - angle
        allocations.append(DescendantBranchAllocation(
            start_angle=angle,
            sweep_angle=width,
            leaf_count=_count_leaves(branch),
        ))
        angle += width
    return tuple(allocations)


def _max_desc_depth(branch: DescendantBranch) -> int:
    """Return the maximum visible descendant depth for one branch."""
    if not branch.children:
        return 1
    return 1 + max(_max_desc_depth(child) for child in branch.children)


def _descendant_label(branch: DescendantBranch, name_lookup) -> str:
    """Get a short label for a descendant branch via the name lookup callable."""
    return name_lookup(branch.person.handle) if branch.person else ""


def _spouse_label(union, name_lookup) -> str | None:
    """Get a short label for a union's spouse via the name lookup callable."""
    if not union.spouse_handle:
        return None
    return name_lookup(union.spouse_handle)


def _descendant_ring_ratios(generation_count: int) -> tuple[float, ...]:
    """Normalized radial weights for the first ``generation_count`` rings.

    Issue #77 (revised profile): the direct-child ring is compact (×0.8),
    the great-grandchild ring dominates (×1.2), and the other rings are
    neutral (×1). Shallower trees take the leading prefix of the ratio table.
    """
    if generation_count < 1:
        raise ValueError("descendant generation count must be positive")
    weights = _DESCENDANT_RING_RATIOS[:generation_count]
    total_weight = sum(weights)
    return tuple(weight / total_weight for weight in weights)


def _allocate_descendant_ring_widths(
    total_depth: float,
    generation_count: int,
    *,
    direct_floor_extra: float = 0.0,
) -> list[float]:
    """Allocate ring widths from the issue #77 revised radial ratios.

    Readability floors are kept: the direct-child ring never drops below its
    medallion/text-stack lane (the marriage-enabled path passes a legacy
    extra so the four-line first-generation stack survives the bands), and
    later rings keep a visible identity lane. On large paper the floors are
    inert and the nominal ratios apply exactly.
    """
    ratios = _descendant_ring_ratios(generation_count)
    widths = [total_depth * ratio for ratio in ratios]
    minimum_direct_visible_width = max(
        8.0,
        total_depth * 0.05,
        _DESCENDANT_DIRECT_MEDALLION_MIN_RING_WIDTH_MM + direct_floor_extra,
    )
    minimum_later_visible_width = min(
        _DESCENDANT_LATER_RING_MIN_WIDTH_MM,
        max(8.0, total_depth * 0.30),
    )
    # The direct-floor transfer runs only on the marriage-enabled path, where
    # carving the bands reduces the person budget and the rebalance must
    # protect the direct-child medallions; the disabled path keeps the pure
    # issue-77 profile exactly.
    if direct_floor_extra > 0.0:
        direct_floor_deficit = max(
            minimum_direct_visible_width - widths[0],
            0.0,
        )
        for offset in range(len(widths) - 1, 0, -1):
            reducible = max(
                widths[offset] - _RING_GAP_MM - minimum_later_visible_width,
                0.0,
            )
            transfer = min(direct_floor_deficit, reducible)
            widths[offset] -= transfer
            widths[0] += transfer
            direct_floor_deficit -= transfer
            if direct_floor_deficit <= 0.0:
                break
    return widths


def _descendant_ring_bounds(
    inner_radius: float,
    outer_radius: float,
    generation_count: int,
    depth: int,
) -> tuple[float, float]:
    """Return ring-local descendant bounds for one supported depth."""
    if generation_count < 1 or depth < 1 or depth > generation_count:
        raise ValueError("descendant depth must be inside the configured generation range")
    total_depth = outer_radius - inner_radius
    widths = _allocate_descendant_ring_widths(total_depth, generation_count)
    ring_inner = inner_radius + sum(widths[: depth - 1])
    return ring_inner, ring_inner + widths[depth - 1] - _RING_GAP_MM


_DESCENDANT_MARRIAGE_BAND_MM = 8.0
# The marriage label joins the recorded date and place with this separator, so
# the band can split them onto two lines again (issue #86). The first value is
# the date (with its marriage emblem), the second the place.
_MARRIAGE_LABEL_SEPARATOR = " · "
# Issue #86: from the second descendant generation the marriage band carries the
# date on its first line and the place on its second, so a distant sector keeps
# both facts instead of sacrificing the place. The direct-child band
# (generation 1) keeps its single line: it closes the ring whose couple stack
# already owns that radial room.
_DESCENDANT_MARRIAGE_TWO_LINE_MIN_DEPTH = 2
# Baseline separation of the two marriage lines as a fraction of the shared
# font size: one em of leading keeps the ascenders and descenders apart.
_DESCENDANT_MARRIAGE_LINE_LEADING_RATIO = 1.15
# Radial envelope of the two-line stack, expressed in font sizes: the leading
# plus one em of glyph height. Both lines must fit inside the band at the
# readability floor, otherwise the band keeps its single line.
_DESCENDANT_MARRIAGE_TWO_LINE_ENVELOPE_RATIO = (
    _DESCENDANT_MARRIAGE_LINE_LEADING_RATIO + 1.0
)
_DESCENDANT_MARRIAGE_LABEL_READABILITY_FLOOR_MM = 1.8
# Issue #90: the marriage DATE had no readable floor. `_font_size_for_width`
# falls back to `_MIN_DATE_FONT_SIZE_MM` (0.25 mm) when the caller names no
# minimum, and the render pass then shares one measured size per crown
# (`min` over its sectors), so a narrow ring rendered every one of its marriage
# dates at a fraction of a millimetre: "les dates de mariage de la troisième
# couronne sont tous petits". This is the collapse #85 fixed for the couple
# NAMES, left in place for the marriage labels.
# The floor reuses the name floor rather than inventing a constant, which keeps
# issue #56 true by construction: a marriage label can never outgrow the
# individuals it concerns, because both are pinned at the same value.
_DESCENDANT_MARRIAGE_FLOOR_MM = _DESCENDANT_NAME_FLOOR_MM


def _descendant_ring_layout(
    inner_radius: float,
    outer_radius: float,
    generation_count: int,
    *,
    show_marriages: bool,
) -> tuple[tuple[tuple[float, float], ...], tuple[tuple[float, float] | None, ...]]:
    """Return person rings and optional marriage bands for the lower fan."""
    if generation_count < 1:
        return (), ()
    if not show_marriages:
        return (
            tuple(
                _descendant_ring_bounds(
                    inner_radius,
                    outer_radius,
                    generation_count,
                    depth,
                )
                for depth in range(1, generation_count + 1)
            ),
            (None,) * generation_count,
        )

    total_depth = outer_radius - inner_radius
    band_width = min(
        _DESCENDANT_MARRIAGE_BAND_MM,
        total_depth / max(generation_count * 4.0, 1.0),
    )
    person_depth = max(0.0, total_depth - generation_count * band_width)
    # The direct-child ring must keep the radial depth it would have had
    # without marriage bands: that depth is what sustains the four-line
    # first-generation stack (name, dates, spouse, spouse dates) through
    # _first_generation_line_layout. Carving bands out of a shallower
    # direct ring makes the layout drop the life-date lanes.
    legacy_ring = _descendant_ring_bounds(
        inner_radius,
        outer_radius,
        generation_count,
        1,
    )
    legacy_ring1_visible = legacy_ring[1] - legacy_ring[0]
    floor_extra = max(
        2 * _RING_GAP_MM,
        legacy_ring1_visible
        - _DESCENDANT_DIRECT_MEDALLION_MIN_RING_WIDTH_MM,
    )
    widths = _allocate_descendant_ring_widths(
        person_depth,
        generation_count,
        direct_floor_extra=floor_extra,
    )

    rings: list[tuple[float, float]] = []
    bands: list[tuple[float, float]] = []
    cursor = inner_radius
    for width in widths:
        ring_inner = cursor
        ring_outer = cursor + width - _RING_GAP_MM
        band_inner = ring_outer
        band_outer = cursor + width + band_width
        rings.append((ring_inner, ring_outer))
        bands.append((band_inner, band_outer))
        cursor = band_outer
    return tuple(rings), tuple(bands)


def _marriage_date_label(full_label: str, year_label: str) -> str:
    """Return the date part of a ``date · place`` marriage label."""
    if year_label:
        return year_label
    if _MARRIAGE_LABEL_SEPARATOR in full_label:
        return full_label.split(_MARRIAGE_LABEL_SEPARATOR, 1)[0].strip()
    return full_label.strip()


def _marriage_place_label(full_label: str) -> str:
    """Return the place part of a ``date · place`` marriage label."""
    if _MARRIAGE_LABEL_SEPARATOR in full_label:
        return full_label.split(_MARRIAGE_LABEL_SEPARATOR, 1)[1].strip()
    return ""


def _marriage_has_emblem(label: str) -> bool:
    """Return whether a marriage label leads with the enlarged emblem.

    The renderers scale a leading U+26AD by ``MARRIAGE_EMBLEM_SCALE`` and skip
    ``textLength`` for such a label: a textLength would rescale every glyph and
    cancel the enlargement. So an emblem label cannot be horizontally
    compressed, while a label without one still can.
    """
    return split_marriage_emblem(label)[0] != ""


def _marriage_line_capacities(
    text_radius: float,
    sweep: float,
    font_size: float,
) -> tuple[float, float]:
    """Return the arc capacity of the (date, place) lines' own radii.

    The two lines of a marriage stack do not sit at the band's mid radius: the
    date line is one half-leading inside it and the place line one half-leading
    outside. Each line therefore has its own arc length, and measuring both at
    the mid radius over-estimates the inner line's usable width. The radii come
    from ``_marriage_line_radii``, the same helper the emitter uses, so the
    measurement and the rendered baselines cannot drift apart.
    """
    date_radius, place_radius = _marriage_line_radii(text_radius, font_size)
    return (
        _ancestor_arc_text_capacity(
            text_radius=date_radius, sweep_angle=sweep
        ),
        _ancestor_arc_text_capacity(
            text_radius=place_radius, sweep_angle=sweep
        ),
    )


def _marriage_line_radii(text_radius: float, font_size: float) -> tuple[float, float]:
    """Return the (date, place) line radii of the two-line marriage stack.

    Shared by the measurement pass and the emitter, so the reserved band and
    the rendered baselines can never drift apart.
    """
    half_leading = font_size * _DESCENDANT_MARRIAGE_LINE_LEADING_RATIO / 2.0
    return text_radius - half_leading, text_radius + half_leading


def _descendant_marriage_plan(
    full_label: str,
    year_label: str,
    *,
    inner_r: float,
    outer_r: float,
    sweep: float,
    common_size: float | None = None,
    depth: int = 1,
) -> tuple[tuple[str, ...], float]:
    """Return the marriage band's line contents and its one font size.

    From the second descendant generation (issue #86) the band carries two
    lines: the date on the first, the place on the second. The split is taken
    only when both lines fit their own arc at a readable size and the two-line
    stack fits the band's radial depth; otherwise the band keeps the
    established single-line contract, whose complete ``date · place`` label
    degrades to the year alone rather than to a truncated place.

    Without a common size the call returns the sector-local fit; with the
    generation's shared size it re-derives the same choice at that size, which
    is stable because the shared size is the smallest local fit.
    """
    band_width = max(0.0, outer_r - inner_r)
    text_radius = (inner_r + outer_r) / 2.0
    capacity = _ancestor_arc_text_capacity(
        text_radius=text_radius,
        sweep_angle=sweep,
    )
    target_size = min(2.8, max(0.8, band_width * 0.42))
    if depth >= _DESCENDANT_MARRIAGE_TWO_LINE_MIN_DEPTH:
        date_label = _marriage_date_label(full_label, year_label)
        place_label = _marriage_place_label(full_label)
        if date_label and place_label:
            # The two-line stack is bounded by the band's radial depth, and
            # that bound is what guarantees each line also fits its own arc:
            # the leading moves a line by only ~0.6 em against a text radius of
            # hundreds of millimetres, so a size satisfying the envelope cannot
            # overflow the arc its own radius offers. The arc capacity is
            # therefore not a second binding constraint on this path -- each
            # line still carries its own arc length as ``max_width`` so the
            # renderer keeps the final physical guard.
            #
            # Issue #90: every measurement below is taken on the arc each line
            # is actually DRAWN on, not on the band's mid radius. The date line
            # sits one half-leading inside the text radius, where its arc is
            # shorter; measuring at the mid radius under-sized the capacity and
            # let an emblem date overflow its own sector.
            #
            # Issue #90: the envelope is no longer allowed to push the shared
            # size under the readability floor either. A band whose radial depth
            # cannot hold the two-line stack AT the floor falls through to the
            # single-line contract below, which fits the year on one line; the
            # floor is never traded for the second line.
            envelope_cap = (
                band_width / _DESCENDANT_MARRIAGE_TWO_LINE_ENVELOPE_RATIO
            )
            probe_size = target_size if common_size is None else min(
                common_size, envelope_cap
            )
            line_capacities = _marriage_line_capacities(
                text_radius, sweep, probe_size
            )
            if common_size is None:
                size = min(
                    target_size,
                    envelope_cap,
                    _font_size_for_width(
                        date_label,
                        target_size=target_size,
                        max_width=line_capacities[0],
                    ),
                    _font_size_for_width(
                        place_label,
                        target_size=target_size,
                        max_width=line_capacities[1],
                    ),
                )
            else:
                # Re-derive the measurement-pass choice at the generation's
                # shared size. The shared size is the smallest sector-local fit
                # of the ring, so both branches agree for the ring's tightest
                # marriage by construction; a much smaller cap means the ring
                # is dominated by another constraint and the two-line split is
                # not warranted at an unreadable size.
                size = min(common_size, envelope_cap)
            # Issue #90: a marriage label is never rendered below the readable
            # floor. Above that, the guard is applied only where the renderer
            # cannot protect itself: an emblem line forbids `textLength` (it
            # would rescale the glyphs and cancel the 1.5x enlargement), so a
            # too-wide emblem line really overflows its sector. A line without
            # an emblem keeps the established behaviour and is compressed by
            # the renderer's `textLength`.
            line_capacities = _marriage_line_capacities(
                text_radius, sweep, size
            )
            if size >= _DESCENDANT_MARRIAGE_FLOOR_MM and all(
                not _marriage_has_emblem(line)
                or estimate_emblem_text_width(line, size)
                <= capacity_at_line + 1e-9
                for line, capacity_at_line in zip(
                    (date_label, place_label), line_capacities
                )
            ):
                return (date_label, place_label), size

    label, size = _descendant_marriage_label_and_size(
        full_label,
        year_label,
        capacity,
        inner_r=inner_r,
        outer_r=outer_r,
        sweep=sweep,
        common_size=common_size,
    )
    if not label:
        return (), 0.0
    return (label,), size


def _shrunk_marriage_size(
    label: str,
    *,
    text_radius: float,
    sweep: float,
    ceiling: float,
) -> float:
    """Return the size that fits *label* in its own arc, at or below *ceiling*.

    Issue #111: a marriage line leads with the enlarged emblem, and an emblem
    line cannot be compressed by the renderer's ``textLength`` (rescaling would
    cancel the 1.5x enlargement). A sector too narrow to carry the crown's
    shared size therefore used to lose its date outright, leaving a coloured
    band with no readable fact. Shrinking the font keeps the date and its
    emblem.

    The size is measured against the arc the line is actually DRAWN on, not the
    band's mid radius: the date line sits one half-leading inside the text
    radius, where its arc is shorter (the same correction issue #90 applied to
    the two-line path). Sizing on the mid radius let a shrunk emblem date
    overflow its own sector by a few per cent.

    The returned size never exceeds *ceiling*, so the crown keeps its shared
    size as the ceiling and issue #56 (a marriage label never outgrows the
    individuals it concerns) still holds. The floor is the absolute date size,
    which is deliberately below the readability floor: this path exists only
    for sectors that would otherwise render nothing at all.
    """
    if sweep <= 0.0:
        return 0.0
    # The leading depends on the size, so solve the fixed point by starting from
    # the ceiling: shrinking only shortens the leading and therefore lengthens
    # the arc, so one pass from the ceiling is the safe (never-overflowing) fit.
    probe = max(ceiling, _MIN_DATE_FONT_SIZE_MM)
    line_radius = _marriage_line_radii(text_radius, probe)[0]
    capacity = _ancestor_arc_text_capacity(
        text_radius=line_radius,
        sweep_angle=sweep,
    )
    if capacity <= 0.0:
        return 0.0
    fitted_size = _font_size_for_width(
        label,
        target_size=ceiling,
        max_width=capacity,
        minimum_size=_MIN_DATE_FONT_SIZE_MM,
    )
    final_radius = _marriage_line_radii(text_radius, fitted_size)[0]
    final_capacity = _ancestor_arc_text_capacity(
        text_radius=final_radius,
        sweep_angle=sweep,
    )
    if estimate_emblem_text_width(label, fitted_size) > final_capacity + 1e-9:
        return 0.0
    return fitted_size


def _descendant_marriage_label_and_size(
    full_label: str,
    year_label: str,
    capacity: float,
    *,
    inner_r: float,
    outer_r: float,
    sweep: float = 0.0,
    common_size: float | None = None,
) -> tuple[str, float]:
    """Return the best-fit single-line label and its font size.

    Without a common size the call computes the sector-local fit as before.
    With a common generation size (measured over every marriage of the ring),
    the label degrades to the year when the full label does not fit at that
    shared size; every marriage of a generation then shares the same font.

    The label choice is made against a readability floor of 1.8 mm: when the
    shared size is capped far below it (issue #56), the full date-and-place
    string is not re-selected at an unreadable size — the year-only label
    chosen during measurement is kept, and only the font size follows the cap.
    """
    if common_size is not None:
        threshold = max(
            common_size, _DESCENDANT_MARRIAGE_LABEL_READABILITY_FLOOR_MM
        )
    else:
        threshold = _DESCENDANT_MARRIAGE_LABEL_READABILITY_FLOOR_MM
    if full_label and (
        estimate_emblem_text_width(full_label, threshold) <= capacity
    ):
        label = full_label
    elif not year_label:
        return "", 0.0
    else:
        label = year_label
    if common_size is not None:
        # Issue #90: a SHARED size must still be honest about the sector it is
        # drawn in. The shared size is the ring's smallest measured fit, but a
        # different label can be selected at render time (the year instead of
        # the full date-and-place), so the fit is re-checked here rather than
        # assumed. An emblem line cannot be compressed by the renderer, so a
        # sector whose arc cannot carry the shared size used to omit its date
        # and keep only its colored band (issue #56).
        #
        # Issue #111: that omission is now the LAST resort. A sector too narrow
        # for the crown's shared size shrinks its own font instead, so the date
        # and its emblem survive wherever any readable-or-smaller size fits.
        if common_size < _DESCENDANT_MARRIAGE_FLOOR_MM:
            shrunk = _shrunk_marriage_size(
                label,
                text_radius=(inner_r + outer_r) / 2.0,
                sweep=sweep,
                ceiling=common_size,
            )
            return (label, shrunk) if shrunk > 0.0 else ("", 0.0)
        if (
            _marriage_has_emblem(label)
            and estimate_emblem_text_width(label, common_size) > capacity
        ):
            shrunk = _shrunk_marriage_size(
                label,
                text_radius=(inner_r + outer_r) / 2.0,
                sweep=sweep,
                ceiling=common_size,
            )
            return (label, shrunk) if shrunk > 0.0 else ("", 0.0)
        return label, common_size
    # Issue #90: the single-line fit is floored exactly like a name. The label
    # choice above is made at the readability threshold, but the SIZE used to
    # fall back to `_MIN_DATE_FONT_SIZE_MM` (0.25 mm) once the arc capacity
    # collapsed — an unreadable date on any print size.
    #
    # Issue #111: this branch is the MEASUREMENT / local-fit pass (no common
    # size), and it feeds `min(sizes)` for the whole crown. It must therefore
    # keep omitting a sector it cannot carry at the readable floor: returning a
    # shrunk size here would drag the crown's shared size down to that of its
    # tightest single sector and render every date in the ring unreadable. The
    # shrink for an impossible sector is applied at render time instead, where
    # the crown's shared size is already fixed.
    font_size = _font_size_for_width(
        label,
        target_size=min(2.8, max(0.8, (outer_r - inner_r) * 0.42)),
        max_width=capacity,
        minimum_size=_DESCENDANT_MARRIAGE_FLOOR_MM,
    )
    if font_size < _DESCENDANT_MARRIAGE_FLOOR_MM:
        return "", 0.0
    if (
        _marriage_has_emblem(label)
        and estimate_emblem_text_width(label, font_size) > capacity
    ):
        return "", 0.0
    return label, font_size


def _emit_descendant_marriage_sector(
    children: list,
    cx: float,
    cy: float,
    inner_r: float,
    outer_r: float,
    start_angle: float,
    sweep: float,
    fill: str,
    labels: dict[str, tuple[str, str]],
    family_handle: str,
    font_size: float | None = None,
    depth: int = 1,
) -> None:
    """Emit one optional descendant marriage sector and its labelled lines."""
    children.append(SceneSector(
        inner_radius=inner_r,
        outer_radius=outer_r,
        start_angle=start_angle,
        sweep_angle=sweep,
        fill=fill,
        stroke=SECTOR_STROKE,
        stroke_width=SECTOR_STROKE_WIDTH,
        cx=cx,
        cy=cy,
    ))
    marriage_data = labels.get(family_handle, ("", "", False))
    full_label, year_label = marriage_data[:2]
    source_ok = bool(marriage_data[2]) if len(marriage_data) >= 3 else False
    if not full_label and not year_label:
        return
    # A place is retained only when it fits at the minimum practical label
    # size: alone on its own line from the second generation (issue #86), or
    # dropped in favour of the year when the band keeps a single line.
    lines, size = _descendant_marriage_plan(
        full_label,
        year_label,
        inner_r=inner_r,
        outer_r=outer_r,
        sweep=sweep,
        common_size=font_size,
        depth=depth,
    )
    if not lines or size <= 0.0:
        return
    text_radius = (inner_r + outer_r) / 2.0
    if len(lines) == 1:
        radii = (text_radius,)
    else:
        # The date is the first line, so it sits nearer the center; the place
        # follows on the second line, further out. Both share the leading
        # helper with the measurement pass so the two cannot drift apart.
        radii = _marriage_line_radii(text_radius, size)
    for content, line_radius in zip(lines, radii):
        children.append(ScenePathText(
            path=_arc_text_path(
                cx,
                cy,
                line_radius,
                start_angle,
                start_angle + sweep,
                lower=True,
            ),
            content=content,
            font_size=size,
            fill=SOURCE_OK_DATE_FILL if source_ok else TEXT_DARK,
            max_width=_ancestor_arc_text_capacity(
                text_radius=line_radius,
                sweep_angle=sweep,
            ),
        ))


def _collect_descendant_marriage_size(
    candidates: dict[int, list[float]],
    depth: int,
    inner_r: float,
    outer_r: float,
    start_angle: float,
    sweep: float,
    labels: dict[str, tuple[str, str]],
    family_handle: str,
) -> None:
    """Record the sector-local fitted size for one marriage, per generation."""
    marriage_data = labels.get(family_handle, ("", "", False))
    full_label, year_label = marriage_data[:2]
    source_ok = bool(marriage_data[2]) if len(marriage_data) >= 3 else False
    if not full_label and not year_label:
        return
    _lines, size = _descendant_marriage_plan(
        full_label,
        year_label,
        inner_r=inner_r,
        outer_r=outer_r,
        sweep=sweep,
        depth=depth,
    )
    if size > 0.0:
        candidates.setdefault(depth, []).append(size)


def layout_descendants(
    canvas: ChartCanvas,
    branches: tuple[DescendantBranch, ...],
    *,
    name_lookup,
    dates_lookup=None,
    source_ok_dates_lookup=None,
    shortener=None,
    portrait_lookup=None,
    highlight_lookup=None,
    show_highlight_markers: bool = False,
    configured_generation_limit: int | None = None,
    descendant_marriages: dict[str, tuple[str, str]] | None = None,
    show_descendant_marriages: bool = False,
) -> SceneNode:
    """Place all descendant medallions in the lower half-circle.

    Generates:
    - Colored annular sectors for each child branch
    - Sub-sectors for grandchildren
    - Curved text labels for children (shortened via *shortener*)
    - A second curved arc with the spouse name prefixed by ``×``
    - Medallions at the midpoint of first-generation sectors only
    - Straight text for grandchildren
    - Three radial continuation dots when the final displayed person has
      recorded children beyond the configured depth

    Highlight markers are opt-in so publication views do not expose tag
    annotations unless explicitly requested.

    ``configured_generation_limit`` is the report's requested descendant
    depth. The production pipeline passes it explicitly; ``None`` preserves
    compatibility for low-level callers that provide only a materialized
    scene.
    """
    if not branches:
        return SceneNode(children=())

    # Allocate every first-generation branch from the densest visible depth,
    # not merely its immediate child count. The text demand is measured per
    # direct-child sector, so a long name gets room without penalising a short
    # neighbouring branch (issue #103).
    display_branches = tuple(reversed(branches))

    all_children: list = []
    measure_only = True
    # The rendered fill is keyed by the direct-child position passed to
    # ``_place_branch``. It is therefore stable across the measurement pass,
    # the render pass, and every nested union below that direct child.
    name_size_candidates: dict[int, list[float]] = {}
    generation_name_sizes: dict[int, float] = {}
    generation_date_sizes: dict[int, float] = {}
    marriage_size_candidates: dict[int, list[float]] = {}
    generation_marriage_sizes: dict[int, float] = {}
    name_cache: dict[str, str] = {}
    date_cache: dict[str, str] = {}
    source_ok_date_cache: dict[str, bool] = {}
    inner_r = canvas.descendant_inner_radius_mm
    outer_r = canvas.descendant_outer_radius_mm
    max_gen = max(_max_desc_depth(b) for b in branches) if branches else 1
    displayed_generation_limit = (
        max_gen
        if configured_generation_limit is None
        else configured_generation_limit
    )
    total_depth = outer_r - inner_r
    ring_bounds, marriage_bands = _descendant_ring_layout(
        inner_r,
        outer_r,
        max_gen,
        show_marriages=show_descendant_marriages,
    )
    angular_budgets = _descendant_angular_budget_profile(ring_bounds)
    rings = _descendant_ring_ratios(max_gen)
    ring_widths = [total_depth * ratio for ratio in rings]
    gen1_inner, gen1_outer = ring_bounds[0]

    def _measured_name_label(handle: str | None) -> str:
        if not handle:
            return ""
        if handle not in name_cache:
            name_cache[handle] = name_lookup(handle)
        return name_cache[handle]

    union_text_demands = {
        branch.position_id: _descendant_first_generation_union_text_demands(
            branch,
            name_lookup=_measured_name_label,
            shortener=shortener,
            inner_radius=gen1_inner,
            outer_radius=gen1_outer,
            combined_couple_labels=max_gen == 2,
        )
        for branch in display_branches
    }
    text_demands = {
        position_id: sum(demands)
        for position_id, demands in union_text_demands.items()
    }
    allocations = _allocate_descendant_branches_by_demand(
        display_branches,
        start_angle=_DESC_START_ANGLE,
        total_sweep=_DESC_TOTAL_SWEEP,
        text_demands=text_demands,
        union_text_demands=union_text_demands,
        angular_budgets=angular_budgets,
    )
    source_allocations = tuple(reversed(allocations))
    cx = canvas.center_cx_mm
    cy = canvas.center_cy_mm

    def _name_label(handle: str | None) -> str:
        if not handle:
            return ""
        if handle not in name_cache:
            name_cache[handle] = name_lookup(handle)
        return name_cache[handle]

    def _date_label(handle: str | None) -> str:
        if dates_lookup is None or not handle:
            return ""
        if handle not in date_cache:
            date_cache[handle] = dates_lookup(handle)
        return date_cache[handle]

    def _date_source_ok(handle: str | None) -> bool:
        if source_ok_dates_lookup is None or not handle:
            return False
        if handle not in source_ok_date_cache:
            try:
                source_ok_date_cache[handle] = bool(source_ok_dates_lookup(handle))
            except Exception:
                source_ok_date_cache[handle] = False
        return source_ok_date_cache[handle]

    def _short(label: str, depth: int) -> str:
        if shortener is None or not label:
            return label
        try:
            return shortener(label, depth)
        except Exception:
            return label

    def _portrait(handle: str | None) -> str | None:
        if measure_only or portrait_lookup is None or not handle:
            return None
        try:
            return portrait_lookup(handle)
        except Exception:
            return None

    def _highlight(handle: str | None) -> bool:
        if (
            measure_only
            or not show_highlight_markers
            or highlight_lookup is None
            or not handle
        ):
            return False
        try:
            return bool(highlight_lookup(handle))
        except Exception:
            return False

    def _fit_generation_name(
        content: str,
        depth: int,
        *,
        target_size: float,
        minimum_size: float,
        max_width: float,
        allow_ellipsis: bool = False,
    ) -> tuple[str, float, float]:
        """Fit a name while keeping one measured size for its generation."""
        common_size = generation_name_sizes.get(depth)
        if not measure_only and common_size is not None:
            fitted, _ignored_size, width_limit = _fit_text_to_width(
                content,
                target_size=common_size,
                minimum_size=common_size,
                max_width=max_width,
                allow_ellipsis=allow_ellipsis,
            )
            return fitted, common_size, width_limit

        fitted, fitted_size, width_limit = _fit_text_to_width(
            content,
            target_size=target_size,
            minimum_size=minimum_size,
            max_width=max_width,
            allow_ellipsis=allow_ellipsis,
        )
        if measure_only:
            if content:
                # Issue #85: the measured size must respect the caller's own
                # floor (`minimum_size`); without it a name whose couple-rail
                # budget was spent came back at the DATE floor and then set the
                # whole generation through `min(sizes)`.
                measured_size = _font_size_for_width(
                    content,
                    target_size=target_size,
                    max_width=max_width,
                    minimum_size=max(
                        minimum_size, _DESCENDANT_NAME_FLOOR_MM
                    ),
                )
                name_size_candidates.setdefault(depth, []).append(measured_size)
                return content, measured_size, width_limit
            return fitted, fitted_size, width_limit
        return fitted, fitted_size, width_limit

    def _fit_generation_couple(
        child_label: str,
        spouse_label: str,
        depth: int,
        *,
        target_size: float,
        minimum_size: float,
        max_width: float,
    ) -> tuple[str, float, float]:
        """Fit a compact couple label at the common generation size."""
        combined = f"{child_label} × {spouse_label}"
        common_size = generation_name_sizes.get(depth)
        if not measure_only and common_size is not None:
            fitted, _ignored_size, width_limit = _fit_text_to_width(
                combined,
                target_size=common_size,
                minimum_size=common_size,
                max_width=max_width,
                allow_ellipsis=False,
            )
            return fitted, common_size, width_limit

        fitted, fitted_size, width_limit = _fit_text_to_width(
            combined,
            target_size=target_size,
            minimum_size=minimum_size,
            max_width=max_width,
            allow_ellipsis=False,
        )
        if measure_only:
            # Issue #85: floor a measured COUPLE label by the caller's floor as
            # well; `minimum_size` used to be dropped here, so a merged couple
            # name could come back below the name readability floor.
            measured_size = _font_size_for_width(
                combined,
                target_size=target_size,
                max_width=max_width,
                minimum_size=max(minimum_size, _DESCENDANT_NAME_FLOOR_MM),
            )
            name_size_candidates.setdefault(depth, []).append(measured_size)
            return combined, measured_size, width_limit
        return fitted, fitted_size, width_limit

    def _fit_generation_stacked_couple(
        depth: int,
        text_radius: float,
        sweep_angle: float,
        *,
        child_label: str,
        spouse_label: str,
        target_size: float,
        minimum_size: float,
        max_width: float,
    ) -> float | None:
        """Fit stacked couple lanes against the common generation size."""
        half_arc = (
            text_radius
            * math.radians(max(sweep_angle, 0.0))
            / 2.0
        )
        # Issue #85: the stacked pair is placed with the same rail separation as
        # every other couple, so its capacity must come from the same tangential
        # budget: the separation PLUS the glyph height. Dividing by the
        # separation alone under-estimated what the pair occupies, which is what
        # let a stacked couple overflow its cell. `half_arc` is HALF the cell's
        # arc, so the pair's budget is `2 * half_arc`.
        local_size = min(
            target_size,
            max(0.0, 2.0 * half_arc - 0.3) / _COUPLE_TANGENTIAL_EM,
        )
        local_size = min(
            local_size,
            _font_size_for_width(
                child_label,
                target_size=local_size,
                max_width=max_width,
            ),
            _font_size_for_width(
                f"× {spouse_label}",
                target_size=local_size,
                max_width=max_width,
            ),
        )
        # Issue #85: a stacked pair is a NAME pair, so its admissible floor is
        # the name readability floor, not `0.75 * minimum_size`. That slack
        # admitted a size in [0.75*min, min) -- e.g. 1.76 mm -- which then became
        # the generation-wide size through `min(candidates)` and rendered a
        # whole crown below the floor.
        stack_floor = max(minimum_size, _DESCENDANT_NAME_FLOOR_MM)
        if local_size < stack_floor or max_width < local_size * 2.1:
            return None
        if measure_only:
            name_size_candidates.setdefault(depth, []).append(local_size)
            return local_size
        return generation_name_sizes.get(depth, local_size)

    def _generation_date_size(depth: int, fallback_name_size: float) -> float:
        """Return one shared descendant date size below its name generation."""
        if depth in generation_date_sizes:
            return generation_date_sizes[depth]
        return _descendant_date_font_size(
            generation_name_sizes.get(depth, fallback_name_size)
        )

    def _target_medallion_radius(depth: int, ring_depth: float) -> float:
        """Return a readable target; individual narrow sectors may omit it."""
        ideal = {1: 8.2, 2: 5.4, 3: 4.0, 4: 3.4, 5: 3.2}.get(depth, 3.2)
        reserved_text_depth = (
            min(36.0, ring_depth * _MEDALLION_TEXT_RESERVE_RATIO)
            if depth == 1
            else min(max(28.0, ring_depth * 0.45), ring_depth * 0.58)
        )
        radial_cap = max(
            0.0,
            (ring_depth - _MEDALLION_EDGE_CLEARANCE_MM - reserved_text_depth) / 2.0,
        )
        return min(ideal, radial_cap)

    def _emit_medallion(
        x: float,
        y: float,
        radius: float,
        label: str,
        portrait: str | None,
        highlighted: bool = False,
        initials_font_size: float | None = None,
    ) -> None:
        if measure_only:
            return
        all_children.append(SceneCircle(
            cx=x,
            cy=y,
            r=radius * (1.1 if portrait else 1.0),
            fill=MEDALLION_FILL,
            stroke=MEDALLION_BORDER,
            stroke_width=0.3,
        ))
        if highlighted:
            all_children.append(SceneMarker(
                cx=x,
                cy=y,
                radius=radius + 1.25,
            ))
        if portrait:
            all_children.append(SceneImage(
                cx=x,
                cy=y,
                r=radius,
                data_uri=portrait,
            ))
            return
        initials = _extract_initials(label) if label else ""
        if initials:
            all_children.append(SceneText(
                x=x,
                y=y + radius * 0.25,
                content=initials,
                font_size=initials_font_size or radius * 0.55,
                fill=TEXT_DARK,
                anchor="middle",
            ))

    def _emit_continuation_dots(
        start_angle: float,
        sweep_angle: float,
        ring_outer: float,
    ) -> None:
        """Render three small dots beyond one final descendant cell."""
        if measure_only or sweep_angle <= 0.0:
            return
        mid_angle = start_angle + sweep_angle / 2.0
        for index in range(3):
            dot_radius = (
                ring_outer
                + _DESCENDANT_CONTINUATION_DOT_OFFSET_MM
                + index * _DESCENDANT_CONTINUATION_DOT_SPACING_MM
            )
            dot_x, dot_y = _polar(cx, cy, dot_radius, mid_angle)
            all_children.append(SceneCircle(
                cx=dot_x,
                cy=dot_y,
                r=_DESCENDANT_CONTINUATION_DOT_RADIUS_MM,
                fill=CONTINUATION_DOT_FILL,
            ))

    def _place_branch(
        branch: DescendantBranch,
        alloc_start: float,
        alloc_sweep: float,
        depth: int,
        branch_index: int,
    ) -> None:
        """Recursively place a branch and its children."""
        mid_angle = alloc_start + alloc_sweep / 2.0
        union_cells = (
            _allocate_descendant_union_cells(
                branch,
                start_angle=alloc_start,
                total_sweep=alloc_sweep,
                reverse_display=True,
                text_demands=union_text_demands.get(branch.position_id),
                angular_budgets=angular_budgets,
            )
            if len(branch.unions) > 1
            else ()
        )
        # ``branch_index`` is the position of the direct child in the root
        # branch tuple and is deliberately kept unchanged during recursion.
        # The background therefore identifies the central child's complete
        # dependency, not one of that child's unions or nested descendants.
        inherited_fill_index = branch_index
        union_cell_fill_indices = {
            cell.union_index: inherited_fill_index
            for cell in union_cells
        }

        if depth <= max_gen:
            gen_inner, gen_outer = ring_bounds[depth - 1]
            ring_width = gen_outer - gen_inner
        else:
            gen_inner = inner_r + sum(ring_widths[: depth - 1])
            ring_width = ring_widths[min(depth - 1, len(ring_widths) - 1)]
            gen_outer = gen_inner + ring_width - _RING_GAP_MM

        # Emit sector for this branch
        if not measure_only:
            if union_cells:
                for cell in union_cells:
                    all_children.append(SceneSector(
                        inner_radius=gen_inner,
                        outer_radius=gen_outer,
                        start_angle=cell.start_angle,
                        sweep_angle=cell.sweep_angle,
                        fill=descendant_generation_fill(
                            union_cell_fill_indices[cell.union_index],
                            depth,
                        ),
                        stroke=SECTOR_STROKE,
                        stroke_width=SECTOR_STROKE_WIDTH,
                        cx=cx,
                        cy=cy,
                    ))
            else:
                fill = descendant_generation_fill(inherited_fill_index, depth)
                all_children.append(SceneSector(
                    inner_radius=gen_inner,
                    outer_radius=gen_outer,
                    start_angle=alloc_start,
                    sweep_angle=alloc_sweep,
                    fill=fill,
                    stroke=SECTOR_STROKE,
                    stroke_width=SECTOR_STROKE_WIDTH,
                    cx=cx,
                    cy=cy,
                ))

        marriage_band = (
            marriage_bands[depth - 1]
            if show_descendant_marriages and depth <= len(marriage_bands)
            else None
        )
        if marriage_band and branch.unions:
            band_inner, band_outer = marriage_band
            marriage_cells = union_cells or (
                _DescendantUnionAllocation(0, (), alloc_start, alloc_sweep),
            )
            marriage_labels = descendant_marriages or {}
            for cell in marriage_cells:
                if not 0 <= cell.union_index < len(branch.unions):
                    continue
                union = branch.unions[cell.union_index]
                has_label = any(marriage_labels.get(union.family_handle, ())[:2])
                # Keep the band as a bridge to children (including those
                # beyond the last visible ring), or to carry a visible fact.
                # Neither reason applies to an empty terminal union cell.
                if not union.child_handles and not has_label:
                    continue
                if measure_only:
                    _collect_descendant_marriage_size(
                        marriage_size_candidates,
                        depth,
                        band_inner,
                        band_outer,
                        cell.start_angle,
                        cell.sweep_angle,
                        marriage_labels,
                        union.family_handle,
                    )
                else:
                    _emit_descendant_marriage_sector(
                        all_children,
                        cx,
                        cy,
                        band_inner,
                        band_outer,
                        cell.start_angle,
                        cell.sweep_angle,
                        descendant_generation_fill(inherited_fill_index, depth),
                        marriage_labels,
                        union.family_handle,
                        font_size=generation_marriage_sizes.get(depth),
                        depth=depth,
                    )

        raw_label = _descendant_label(branch, _name_label)
        child_label = _short(raw_label, depth)

        spouse_entries: list[tuple[str, str, str]] = []
        # Every displayed descendant generation keeps its couple label. This
        # includes the final ring, where there is no child ring to associate
        # with the union but the spouse remains part of the displayed couple.
        for union in branch.unions:
            if union.spouse_handle:
                sp_raw = _spouse_label(union, _name_label)
                if sp_raw:
                    spouse_entries.append(
                        (
                            union.spouse_handle,
                            sp_raw,
                            _short(sp_raw, depth),
                        )
                    )

        spouse_handle = spouse_entries[0][0] if spouse_entries else None
        spouse_medallion_label = spouse_entries[0][1] if spouse_entries else None
        spouse_display_name = " / ".join(
            entry[2] for entry in spouse_entries if entry[2]
        )
        collapsed_private_couple = (
            raw_label == "Personne privée"
            and spouse_medallion_label == "Personne privée"
        )
        if collapsed_private_couple:
            child_label = "Personnes privées"
            spouse_display_name = ""

        def _spouse_entry_for_union(
            union_index: int,
        ) -> tuple[str, str, str] | None:
            if not 0 <= union_index < len(branch.unions):
                return None
            union = branch.unions[union_index]
            if not union.spouse_handle:
                return None
            raw = _spouse_label(union, _name_label)
            if not raw:
                return None
            return (
                union.spouse_handle,
                raw,
                _short(raw, depth),
            )

        def _union_cell_content(
            union_index: int,
        ) -> tuple[str, tuple[str, str, str] | None]:
            """Return the privacy-safe child/spouse content for one union cell."""
            entry = _spouse_entry_for_union(union_index)
            if (
                raw_label == "Personne privée"
                and entry is not None
                and entry[1] == "Personne privée"
            ):
                return "Personnes privées", None
            return _short(raw_label, depth), entry

        def _emit_highlight_markers(
            marker_start: float,
            marker_sweep: float,
            marker_spouse_handle: str | None,
        ) -> None:
            """Render highlight markers in one branch or union cell."""
            if measure_only:
                return
            marker_radius = min(2.0, max(1.1, ring_width * 0.08))
            marker_distance = max(
                gen_inner + marker_radius + 1.0,
                gen_outer - marker_radius - 1.0,
            )
            marker_mid_angle = marker_start + marker_sweep / 2.0
            highlighted_angles = []
            if _highlight(branch.person.handle if branch.person else None):
                highlighted_angles.append(marker_mid_angle)
            if _highlight(marker_spouse_handle):
                highlighted_angles.append(
                    marker_mid_angle + min(2.0, marker_sweep * 0.12)
                )
            for marker_angle in highlighted_angles:
                marker_x, marker_y = _polar(
                    cx,
                    cy,
                    marker_distance,
                    marker_angle,
                )
                all_children.append(SceneMarker(
                    cx=marker_x,
                    cy=marker_y,
                    radius=marker_radius,
                ))

        def _emit_rail_pair(
            rail_x: float,
            rail_y: float,
            rail_rotation: float,
            name_label: str,
            dates_label: str,
            *,
            size: float,
            date_size: float,
            lane_width: float,
        ) -> None:
            """Emit one radial rail: the name, then its life years on that line.

            Issue #83: every displayed couple keeps two rails, and each
            person's dates travel inline on that person's own rail, one
            typographic point below the name's size. Both runs are laid end to
            end and centred as one block on the rail midpoint, so the line
            stays inside its sector and the two runs never overlap. The caller
            has already bounded *size* to the rail's capacity; the renderer's
            ``max_width`` handles any residual physical compression.
            """
            if measure_only or (not name_label and not dates_label):
                return
            name_width = (
                estimate_text_width(name_label, size) if name_label else 0.0
            )
            dates_width = (
                estimate_text_width(dates_label, date_size) if dates_label else 0.0
            )
            gap = size * 0.35 if (name_label and dates_label) else 0.0
            total = name_width + gap + dates_width

            angle = math.radians(rail_rotation)
            axis_x, axis_y = math.cos(angle), math.sin(angle)
            runs: list[tuple[str, float, float, str]] = []
            if name_label:
                runs.append((
                    name_label,
                    -total / 2.0 + name_width / 2.0,
                    size,
                    TEXT_DARK,
                ))
            if dates_label:
                runs.append((
                    dates_label,
                    total / 2.0 - dates_width / 2.0,
                    date_size,
                    TEXT_GREY,
                ))
            for content, offset, run_size, color in runs:
                all_children.append(SceneText(
                    x=rail_x + axis_x * offset,
                    y=rail_y + axis_y * offset,
                    content=content,
                    font_size=run_size,
                    fill=color,
                    anchor="middle",
                    rotation=rail_rotation,
                    max_width=lane_width,
                ))

        def _emit_dense_first_generation_lines(
            start_angle: float,
            sweep_angle: float,
            dense_lines: list[tuple[str, bool, str]],
        ) -> None:
            """Render one dense first-generation union cell."""
            dense_lines = [line for line in dense_lines if line[0]]
            if not dense_lines:
                return
            text_start = gen_inner + 2.0
            text_end = med_text_inner - 2.0
            radial_span = max(0.0, text_end - text_start)
            if len(dense_lines) == 1:
                first_line_offset = radial_span / 2.0
                line_gap = 0.0
            else:
                maximum_line_gap = radial_span / (len(dense_lines) - 1)
                preferred_line_gap = max(
                    _DESCENDANT_FIRST_GEN_LINE_GAP_MM,
                    radial_span / (len(dense_lines) + 1),
                )
                line_gap = min(preferred_line_gap, maximum_line_gap)
                first_line_offset = (
                    radial_span - line_gap * (len(dense_lines) - 1)
                ) / 2.0
            for line_index, (content, is_name, fill_color) in enumerate(dense_lines):
                line_r = text_start + first_line_offset + line_gap * line_index
                angular_width = max(
                    0.0,
                    line_r * math.radians(max(sweep_angle - 1.0, 0.0)) - 2.0,
                )
                if is_name:
                    fitted, fitted_size, width_limit = _fit_generation_name(
                        content,
                        depth,
                        target_size=_DESCENDANT_DENSE_FIRST_GEN_TARGET_MM,
                        minimum_size=_DESCENDANT_DENSE_FIRST_GEN_MIN_FONT_MM,
                        max_width=angular_width,
                    )
                else:
                    date_size = _generation_date_size(depth, 3.4)
                    if date_size <= 0.0:
                        continue
                    fitted, fitted_size, width_limit = _fit_text_to_width(
                        content,
                        target_size=date_size,
                        minimum_size=date_size,
                        max_width=angular_width,
                        allow_ellipsis=False,
                    )
                if not fitted or measure_only:
                    continue
                all_children.append(ScenePathText(
                    path=_arc_text_path(
                        cx,
                        cy,
                        line_r,
                        start_angle,
                        start_angle + sweep_angle,
                        lower=True,
                    ),
                    content=fitted,
                    font_size=fitted_size,
                    fill=fill_color,
                    max_width=width_limit,
                ))

        def _emit_single_generation_lines(
            start_angle: float,
            sweep_angle: float,
            single_lines: list[tuple[str, bool, str]],
        ) -> None:
            """Render one first-generation cell in the single-ring mode."""
            single_lines = [line for line in single_lines if line[0]]
            if not single_lines:
                return
            text_start = gen_inner + 4.0
            text_end = max(text_start, med_text_inner - 2.0)
            radial_span = max(0.0, text_end - text_start)
            for line_index, (content, is_name, fill_color) in enumerate(single_lines):
                line_r = (
                    text_start
                    + radial_span * (line_index + 0.5) / len(single_lines)
                )
                angular_width = max(
                    0.0,
                    line_r * math.radians(max(sweep_angle - 1.0, 0.0)) - 2.0,
                )
                if is_name:
                    fitted, fitted_size, width_limit = _fit_generation_name(
                        content,
                        depth,
                        target_size=outer_r * (12 / 600),
                        minimum_size=4.0,
                        max_width=angular_width,
                    )
                else:
                    date_size = _generation_date_size(depth, outer_r * (9.5 / 600))
                    if date_size <= 0.0:
                        continue
                    fitted, fitted_size, width_limit = _fit_text_to_width(
                        content,
                        target_size=date_size,
                        minimum_size=date_size,
                        max_width=angular_width,
                        allow_ellipsis=False,
                    )
                if not fitted or measure_only:
                    continue
                all_children.append(ScenePathText(
                    path=_arc_text_path(
                        cx,
                        cy,
                        line_r,
                        start_angle,
                        start_angle + sweep_angle,
                        lower=True,
                    ),
                    content=fitted,
                    font_size=fitted_size,
                    fill=fill_color,
                    max_width=width_limit,
                ))

        # Place one portrait medallion or a tangent couple pair when the local
        # sector can sustain a readable circle. A narrow sector falls back to
        # text-only without shrinking every other medallion in its generation.
        # The requested default keeps the descendant GEN1 medallions as the
        # visual entry points, but removes every medallion from GEN2 onward.
        # Text and couple labels remain available in those rings.
        # A multi-union branch gets one local couple pair per cell; the single
        # branch-level pair would straddle the union boundary. Deep-generation
        # cells stay text-only, matching their ring's medallion policy.
        show_medallion = depth == 1 and not union_cells
        adaptive_single_generation = max_gen == 1
        adaptive_dense = max_gen >= 3
        if show_medallion and adaptive_single_generation:
            has_spouse = bool(spouse_handle and spouse_medallion_label)
            med_capacity = _maximum_medallion_radius(
                inner_radius=gen_inner,
                outer_radius=gen_outer,
                sweep_angle=alloc_sweep,
                occupants=2 if has_spouse else 1,
                edge="outer",
                margin=0.8,
            )
            # Reserve the portrait border as well as the enlarged image radius.
            # The larger portrait remains in the outer crown, where it no
            # longer competes with the text lanes.
            med_visual_target = outer_r * _DESCENDANT_MEDALLION_TARGET_RATIO * 1.1
            med_visual_r = min(med_capacity, med_visual_target)
            med_border_r = (
                med_visual_r / 1.1
                if med_visual_r / 1.1 >= _MIN_INITIALS_MEDALLION_RADIUS_MM
                else 0.0
            )
            pair_offset = med_visual_r * 1.075 if has_spouse else 0.0
            if med_border_r > 0:
                target_center_radius = max(
                    0.0,
                    gen_outer - 0.8 - med_visual_r,
                )
                med_text_inner = max(
                    gen_inner,
                    target_center_radius - med_visual_r - 6.0,
                )
                med_r_pos = (
                    math.sqrt(max(0.0, target_center_radius**2 - pair_offset**2))
                    if has_spouse
                    else target_center_radius
                )
            else:
                med_text_inner = gen_outer
                med_r_pos = gen_outer
        elif show_medallion and adaptive_dense:
            has_spouse = bool(spouse_handle and spouse_medallion_label)
            med_capacity = _maximum_medallion_radius(
                inner_radius=gen_inner,
                outer_radius=gen_outer,
                sweep_angle=alloc_sweep,
                occupants=2 if has_spouse else 1,
                edge="outer",
                margin=0.8,
            )
            med_target = _target_medallion_radius(depth, gen_outer - gen_inner)
            if min(med_capacity, med_target) >= _MIN_INITIALS_MEDALLION_RADIUS_MM:
                med_border_r = min(med_capacity, med_target)
            else:
                med_border_r = 0.0
            pair_offset = med_border_r * 1.075
            if med_border_r > 0:
                target_center_radius = gen_outer - 0.8 - med_border_r
                med_text_inner = target_center_radius - med_border_r
                med_r_pos = (
                    math.sqrt(max(0.0, target_center_radius**2 - pair_offset**2))
                    if has_spouse
                    else target_center_radius
                )
            else:
                med_text_inner = gen_outer
                med_r_pos = gen_outer
        elif show_medallion:
            med_border_r = outer_r * ((20 / 600) if depth == 1 else (14 / 600))
            # The fixed mockup rails (245/600, 397/600) were anchored to the
            # pre-#57 two-ring geometry. Anchor the medallions to the actual
            # ring bounds instead so they stay inside the new radial profile.
            med_r_pos = gen_inner + ring_width * (0.30 if depth == 1 else 0.45)
            pair_offset = outer_r * (20 / 600)
            med_text_inner = med_r_pos - med_border_r

            # The direct-child couple label is rendered after these portraits.
            # On compact two-ring pages, keep both primitives only when a
            # readable label lane can clear the portrait envelope; otherwise
            # prefer the complete identity label over a hidden or overpainted
            # medallion.
            if depth == 1 and med_border_r > 0.5:
                medallion_radial_extent = (
                    math.hypot(med_r_pos, pair_offset)
                    + med_border_r * 1.1
                )
                label_font_capacity = (
                    gen_outer
                    - _RING_GAP_MM
                    - _MEDALLION_EDGE_CLEARANCE_MM
                    - medallion_radial_extent
                )
                if label_font_capacity < _DIRECT_LABEL_MIN_FONT_SIZE_MM:
                    med_border_r = 0.0
                    med_r_pos = gen_outer
                    pair_offset = 0.0
                    med_text_inner = gen_outer
        else:
            med_border_r = 0.0
            med_r_pos = gen_outer
            pair_offset = 0.0
            # Without a GEN2+ medallion, let the text use the complete ring.
            med_text_inner = gen_outer

        if med_border_r > 0.5:
            mx, my = _polar(cx, cy, med_r_pos, mid_angle)
            child_portrait_data = _portrait(
                branch.person.handle if branch.person else None
            )
            if spouse_handle and spouse_medallion_label:
                angle_rad = math.radians(mid_angle)
                tangent_x = math.cos(angle_rad)
                tangent_y = math.sin(angle_rad)
                spouse_portrait_data = _portrait(spouse_handle)
                child_radius = (
                    med_border_r / 1.1
                    if adaptive_dense and child_portrait_data
                    else med_border_r
                )
                spouse_radius = (
                    med_border_r / 1.1
                    if adaptive_dense and spouse_portrait_data
                    else med_border_r
                )
                _emit_medallion(
                    mx - tangent_x * pair_offset,
                    my - tangent_y * pair_offset,
                    child_radius,
                    child_label or raw_label,
                    child_portrait_data,
                    _highlight(branch.person.handle),
                    initials_font_size=(3.1 if adaptive_dense else None),
                )
                _emit_medallion(
                    mx + tangent_x * pair_offset,
                    my + tangent_y * pair_offset,
                    spouse_radius,
                    spouse_medallion_label,
                    spouse_portrait_data,
                    _highlight(spouse_handle),
                    initials_font_size=(3.1 if adaptive_dense else None),
                )
            else:
                child_radius = (
                    med_border_r / 1.1
                    if adaptive_dense and child_portrait_data
                    else med_border_r
                )
                _emit_medallion(
                    mx,
                    my,
                    child_radius,
                    child_label or raw_label,
                    child_portrait_data,
                    _highlight(branch.person.handle),
                    initials_font_size=(3.1 if adaptive_dense else None),
                )
        elif not union_cells:
            # Later-generation people are text-only by design. When highlight
            # markers are enabled, keep their citation signal visible with a
            # small diamond in the same sector instead of dropping it.
            _emit_highlight_markers(alloc_start, alloc_sweep, spouse_handle)

        if union_cells and depth == 1:
            union_text_inners: list[float] = []
            for cell in union_cells:
                cell_child_label, entry = _union_cell_content(cell.union_index)
                cell_spouse_handle = entry[0] if entry else None
                cell_spouse_label = entry[2] if entry else ""
                cell_has_spouse = bool(cell_spouse_handle and cell_spouse_label)
                cell_med_capacity = _maximum_medallion_radius(
                    inner_radius=gen_inner,
                    outer_radius=gen_outer,
                    sweep_angle=cell.sweep_angle,
                    occupants=2 if cell_has_spouse else 1,
                    edge="inner" if max_gen == 2 else "outer",
                    margin=0.8,
                )
                if adaptive_single_generation:
                    cell_visual_target = (
                        outer_r * _DESCENDANT_MEDALLION_TARGET_RATIO * 1.1
                    )
                    cell_visual_r = min(cell_med_capacity, cell_visual_target)
                    cell_border_r = (
                        cell_visual_r / 1.1
                        if cell_visual_r / 1.1 >= _MIN_INITIALS_MEDALLION_RADIUS_MM
                        else 0.0
                    )
                    cell_pair_offset = (
                        cell_visual_r * 1.075 if cell_has_spouse else 0.0
                    )
                    if cell_border_r > 0:
                        cell_center_radius = max(
                            0.0,
                            gen_outer - 0.8 - cell_visual_r,
                        )
                        cell_text_inner = max(
                            gen_inner,
                            cell_center_radius - cell_visual_r - 6.0,
                        )
                        cell_med_r_pos = (
                            math.sqrt(
                                max(
                                    0.0,
                                    cell_center_radius**2 - cell_pair_offset**2,
                                )
                            )
                            if cell_has_spouse
                            else cell_center_radius
                        )
                    else:
                        cell_text_inner = gen_outer
                        cell_med_r_pos = gen_outer
                else:
                    cell_target = (
                        _target_medallion_radius(depth, gen_outer - gen_inner)
                        if adaptive_dense
                        else outer_r * (20 / 600)
                    )
                    cell_border_r = min(cell_med_capacity, cell_target)
                    if cell_border_r < _MIN_INITIALS_MEDALLION_RADIUS_MM:
                        cell_border_r = 0.0
                    cell_pair_offset = (
                        cell_border_r * 1.075 if cell_has_spouse else 0.0
                    )
                    if cell_border_r > 0:
                        if max_gen == 2:
                            # The couple labels occupy the outer half of the
                            # direct-child ring; keep union-cell medallions in
                            # the inner section of that ring instead of
                            # placing them through those labels.
                            cell_med_r_pos = gen_inner + ring_width * 0.30
                            cell_text_inner = min(
                                gen_outer,
                                cell_med_r_pos + cell_border_r + 1.0,
                            )
                        else:
                            cell_center_radius = gen_outer - 0.8 - cell_border_r
                            cell_text_inner = max(
                                gen_inner,
                                cell_center_radius - cell_border_r - 1.0,
                            )
                            cell_med_r_pos = (
                                math.sqrt(
                                    max(
                                        0.0,
                                        cell_center_radius**2 - cell_pair_offset**2,
                                    )
                                )
                                if cell_has_spouse
                                else cell_center_radius
                            )
                    else:
                        cell_text_inner = gen_outer
                        cell_med_r_pos = gen_outer
                cell_mid_angle = cell.start_angle + cell.sweep_angle / 2.0
                union_text_inners.append(cell_text_inner)
                if cell_border_r <= 0.5:
                    _emit_highlight_markers(
                        cell.start_angle,
                        cell.sweep_angle,
                        cell_spouse_handle,
                    )
                    continue
                if measure_only:
                    continue
                cell_mx, cell_my = _polar(
                    cx,
                    cy,
                    cell_med_r_pos,
                    cell_mid_angle,
                )
                cell_child_portrait = _portrait(
                    branch.person.handle if branch.person else None
                )
                if cell_has_spouse:
                    angle_rad = math.radians(cell_mid_angle)
                    tangent_x = math.cos(angle_rad)
                    tangent_y = math.sin(angle_rad)
                    cell_spouse_portrait = _portrait(cell_spouse_handle)
                    cell_child_radius = (
                        cell_border_r / 1.1
                        if cell_child_portrait
                        else cell_border_r
                    )
                    cell_spouse_radius = (
                        cell_border_r / 1.1
                        if cell_spouse_portrait
                        else cell_border_r
                    )
                    _emit_medallion(
                        cell_mx - tangent_x * cell_pair_offset,
                        cell_my - tangent_y * cell_pair_offset,
                        cell_child_radius,
                        cell_child_label or raw_label,
                        cell_child_portrait,
                        _highlight(branch.person.handle),
                        initials_font_size=(3.1 if adaptive_dense else None),
                    )
                    _emit_medallion(
                        cell_mx + tangent_x * cell_pair_offset,
                        cell_my + tangent_y * cell_pair_offset,
                        cell_spouse_radius,
                        cell_spouse_label,
                        cell_spouse_portrait,
                        _highlight(cell_spouse_handle),
                        initials_font_size=(3.1 if adaptive_dense else None),
                    )
                else:
                    cell_child_radius = (
                        cell_border_r / 1.1
                        if cell_child_portrait
                        else cell_border_r
                    )
                    _emit_medallion(
                        cell_mx,
                        cell_my,
                        cell_child_radius,
                        cell_child_label or raw_label,
                        cell_child_portrait,
                        _highlight(branch.person.handle),
                        initials_font_size=(3.1 if adaptive_dense else None),
                    )
            if union_text_inners:
                med_text_inner = min(union_text_inners)

        if union_cells and depth > 1:
            # Multi-union cells at deeper generations are intentionally
            # text-only, so preserve one highlight marker pair per cell rather
            # than falling back to a marker at the shared branch midpoint.
            for cell in union_cells:
                entry = _spouse_entry_for_union(cell.union_index)
                _emit_highlight_markers(
                    cell.start_angle,
                    cell.sweep_angle,
                    entry[0] if entry else None,
                )

        # Labels use ring-local capacity in dense reports. The standard two-ring
        # publication geometry remains byte-for-byte compatible below.
        if child_label and adaptive_single_generation:
            child_dates = (
                _date_label(branch.person.handle)
                if dates_lookup is not None and branch.person
                else ""
            )
            if union_cells:
                cell_specs = []
                for cell in union_cells:
                    cell_child_label, entry = _union_cell_content(cell.union_index)
                    lines = [
                        (cell_child_label, True, TEXT_DARK),
                        (child_dates, False, TEXT_GREY),
                    ]
                    if entry:
                        lines.append((f"× {entry[2]}", True, TEXT_DARK))
                        spouse_date = (
                            _date_label(entry[0])
                            if dates_lookup is not None
                            else ""
                        )
                        lines.append((spouse_date, False, TEXT_GREY))
                    cell_specs.append((cell.start_angle, cell.sweep_angle, lines))
            else:
                spouse_date_parts: list[str] = []
                if dates_lookup is not None:
                    for handle, _spouse_raw, _spouse_short in spouse_entries:
                        date_label = _date_label(handle)
                        if date_label:
                            spouse_date_parts.append(date_label)
                spouse_dates = " / ".join(spouse_date_parts)
                lines = [
                    (child_label, True, TEXT_DARK),
                    (child_dates, False, TEXT_GREY),
                    (
                        f"× {spouse_display_name}" if spouse_display_name else "",
                        True,
                        TEXT_DARK,
                    ),
                    (
                        spouse_dates if spouse_display_name else "",
                        False,
                        TEXT_GREY,
                    ),
                ]
                cell_specs = [(alloc_start, alloc_sweep, lines)]
            for cell_start, cell_sweep, lines in cell_specs:
                _emit_single_generation_lines(cell_start, cell_sweep, lines)
        elif child_label and (
            depth > 1
            or adaptive_dense
        ):
            child_dates = (
                _date_label(branch.person.handle)
                if dates_lookup is not None and branch.person
                else ""
            )
            if depth == 1 and adaptive_dense:
                if union_cells:
                    cell_specs = []
                    for cell in union_cells:
                        cell_child_label, entry = _union_cell_content(cell.union_index)
                        lines = [
                            (cell_child_label, True, TEXT_DARK),
                            (child_dates, False, TEXT_GREY),
                        ]
                        if entry:
                            lines.append((f"× {entry[2]}", True, TEXT_DARK))
                            spouse_date = (
                                _date_label(entry[0])
                                if dates_lookup is not None
                                else ""
                            )
                            lines.append((spouse_date, False, TEXT_GREY))
                        cell_specs.append((cell.start_angle, cell.sweep_angle, lines))
                    for cell_start, cell_sweep, lines in cell_specs:
                        _emit_dense_first_generation_lines(
                            cell_start,
                            cell_sweep,
                            lines,
                        )
                else:
                    lines = [
                        (child_label, True, TEXT_DARK),
                        (child_dates, False, TEXT_GREY),
                    ]
                    for spouse_handle, _spouse_raw, spouse_short in spouse_entries:
                        lines.append((f"× {spouse_short}", True, TEXT_DARK))
                        spouse_dates = (
                            _date_label(spouse_handle)
                            if dates_lookup is not None
                            else ""
                        )
                        if spouse_dates:
                            lines.append((spouse_dates, False, TEXT_GREY))
                    lines = [line for line in lines if line[0]]
                    text_start = gen_inner + 2.0
                    text_end = med_text_inner - 2.0
                    for (content, is_name, fill_color), line_r in _first_generation_line_layout(
                        lines,
                        text_start=text_start,
                        text_end=text_end,
                    ):
                        angular_width = max(
                            0.0,
                            line_r * math.radians(max(alloc_sweep - 1.0, 0.0)) - 2.0,
                        )
                        if is_name:
                            fitted, fitted_size, width_limit = _fit_generation_name(
                                content,
                                depth,
                                target_size=_DESCENDANT_DENSE_FIRST_GEN_TARGET_MM,
                                minimum_size=_DESCENDANT_DENSE_FIRST_GEN_MIN_FONT_MM,
                                max_width=angular_width,
                            )
                        else:
                            date_size = _generation_date_size(depth, 4.5)
                            if date_size <= 0.0:
                                continue
                            fitted, fitted_size, width_limit = _fit_text_to_width(
                                content,
                                target_size=date_size,
                                minimum_size=date_size,
                                max_width=angular_width,
                                allow_ellipsis=False,
                            )
                        if not fitted:
                            continue
                        if not measure_only:
                            all_children.append(ScenePathText(
                                path=_arc_text_path(
                                    cx,
                                    cy,
                                    line_r,
                                    alloc_start,
                                    alloc_start + alloc_sweep,
                                    lower=True,
                                ),
                                content=fitted,
                                font_size=fitted_size,
                                fill=fill_color,
                                max_width=width_limit,
                            ))
            else:
                text_start = gen_inner + 2.0
                text_end = med_text_inner - 2.0
                text_width = max(0.0, text_end - text_start)
                name_target = _descendant_name_target(depth)
                # Issue #85: the depth floor must not undercut the declared name
                # readability floor (2.0 mm). This used to read 1.8 for depth 3+
                # -- below the contract -- so a name could be measured and then
                # rendered under the floor even with no under-floor candidate in
                # the generation.
                name_minimum = (
                    3.2 if depth == 2
                    else max(_DESCENDANT_NAME_FLOOR_MM, 1.8 if depth >= 3 else 2.8)
                )
                # Issue #83: the spouse's dates ride its own rail, so resolve
                # them once for the whole branch's intermediate block.
                spouse_dates = " / ".join(
                    date
                    for date in (
                        _date_label(handle)
                        for handle, _raw, _short_name in spouse_entries
                    )
                    if date
                ) if dates_lookup is not None else ""

                def _render_intermediate_block(
                    block_mid_angle: float,
                    block_sweep: float,
                    block_child_label: str,
                    block_spouse: str,
                    block_child_dates: str = "",
                    block_spouse_dates: str = "",
                ) -> None:
                    """Render one intermediate-generation block or union cell."""
                    text_r = (text_start + text_end) / 2.0
                    base_x, base_y = _polar(cx, cy, text_r, block_mid_angle)
                    rotation = _outward_radial_rotation(block_mid_angle)
                    angular_capacity = max(
                        0.0,
                        text_r * math.radians(max(block_sweep - 0.25, 0.0)) - 1.0,
                    )
                    if block_spouse and depth >= 2:
                        # Issue #85: a fixed 2.1° generation floor is a useful
                        # allocation demand, but it is not the physical test for
                        # every cell. The actual couple needs the arc occupied by
                        # its two baselines plus one glyph box. Compute that
                        # requirement from the rail size this cell will render at;
                        # only omit the pair when this FINAL cell is genuinely too
                        # narrow for those two lines.
                        couple_size = max(
                            _DESCENDANT_NAME_FLOOR_MM,
                            min(
                                name_target,
                                angular_capacity / _COUPLE_TANGENTIAL_EM
                                if angular_capacity > 0.0
                                else 0.0,
                            ),
                        )
                        required_sweep = math.degrees(
                            _COUPLE_TANGENTIAL_EM * couple_size / text_r
                        ) if text_r > 0.0 else float("inf")
                        if block_sweep + 1e-9 < required_sweep:
                            # First fallback: keep both identities on one radial
                            # line. This often fits even when two parallel rails
                            # do not (the reporter's Margaux/Jean pair is 47.9 mm
                            # at 2.0 mm inside a 58.7 mm radial lane). Dates are
                            # optional secondary data and are intentionally omitted
                            # in this compact mode so both names stay complete.
                            merged_label = f"{block_child_label} × {block_spouse}"
                            common_size = generation_name_sizes.get(depth)
                            if measure_only:
                                measured_size = _font_size_for_width(
                                    merged_label,
                                    target_size=name_target,
                                    max_width=text_width,
                                    minimum_size=_DESCENDANT_NAME_FLOOR_MM,
                                )
                                name_size_candidates.setdefault(depth, []).append(
                                    measured_size
                                )
                                return
                            merged_size = common_size or name_target
                            merged_width = estimate_text_width(
                                merged_label, merged_size
                            )
                            if (
                                merged_size >= _DESCENDANT_NAME_FLOOR_MM
                                and merged_width <= text_width + 1e-9
                            ):
                                if not measure_only:
                                    all_children.append(SceneText(
                                        x=base_x,
                                        y=base_y,
                                        content=merged_label,
                                        font_size=merged_size,
                                        fill=TEXT_DARK,
                                        anchor="middle",
                                        rotation=rotation,
                                        max_width=text_width,
                                    ))
                                return
                            # Last resort: retain the sector but omit the text.
                            return


                    if block_spouse:
                        # Issue #83: a couple always gets two parallel radial
                        # rails, and each person's dates travel inline on that
                        # person's own rail (one typographic point below the
                        # name). Two rails must fit side by side inside the
                        # cell, so a narrow sector reduces the rail size
                        # instead of merging both identities onto one line.
                        # Issue #85: a rail's `max_width` bounds the text it lays
                        # along the RADIUS — a rail's baseline runs from the centre
                        # outwards, so the label length is radial and the ring's
                        # text depth is the correct budget. It must NOT be the
                        # cell's arc: the arc is a few millimetres for a narrow
                        # cell while a name needs tens, and Cairo converts that
                        # ratio into `scale_x = max_width / natural_width`, which
                        # squashed labels down to 7.5% of their width in the
                        # exported PDF.
                        rail_lane_width = max(text_width, angular_capacity * 0.92)
                        tangential_size = angular_capacity / _COUPLE_TANGENTIAL_EM
                        rail_target = min(name_target, tangential_size)
                        # Issue #85: the couple rail budget (`tangential_size`)
                        # can be spent entirely on a narrow cell, which used to
                        # let the names shrink past the readability floor. A name
                        # never goes below that floor: the renderer's horizontal
                        # compression absorbs what does not fit.
                        rail_minimum = min(name_minimum, tangential_size)
                        # Issue #85: never raise the floor above what the cell can
                        # hold. `max(..., name_minimum * 0.75)` used to do exactly
                        # that, so the measured candidate exceeded the cell's own
                        # capacity and the render-time cap then pulled that one
                        # cell back down -- splitting a generation across two
                        # sizes. The floor still applies wherever it fits.
                        rail_minimum = max(
                            rail_minimum,
                            min(_DESCENDANT_NAME_FLOOR_MM, tangential_size),
                        )
                        if union_cells:
                            stack_size = _fit_generation_stacked_couple(
                                depth,
                                text_r,
                                block_sweep,
                                child_label=block_child_label,
                                spouse_label=block_spouse,
                                target_size=rail_target,
                                minimum_size=rail_minimum,
                                max_width=text_width,
                            )
                        else:
                            stack_size = None
                        if stack_size is not None:
                            child_size = spouse_size = stack_size
                        else:
                            _child_fit, child_size, _child_width = (
                                _fit_generation_name(
                                    block_child_label,
                                    depth,
                                    target_size=rail_target,
                                    minimum_size=rail_minimum,
                                    max_width=text_width,
                                )
                            )
                            _spouse_fit, spouse_size, _spouse_width = (
                                _fit_generation_name(
                                    f"\u00d7 {block_spouse}",
                                    depth,
                                    target_size=rail_target,
                                    minimum_size=rail_minimum,
                                    max_width=text_width,
                                )
                            )
                        rail_size = max(child_size, spouse_size)
                        # Issue #85: the pair must fit across the cell's arc once
                        # the rail separation AND the glyph height are counted.
                        # Dividing by the separation alone left the couple sized
                        # for less arc than its two text lines occupy, which is
                        # what let a name bite into the neighbouring rail line.
                        pair_capacity = angular_capacity / _COUPLE_TANGENTIAL_EM
                        if rail_size > pair_capacity > 0.0:
                            rail_size = pair_capacity
                            child_size = min(child_size, rail_size)
                            spouse_size = min(spouse_size, rail_size)
                        # Never shrink below the readable floor: a cell that cannot
                        # hold two readable rails degrades by compression (the
                        # renderer's `max_width`) and by spilling past its own line,
                        # not by unreadable type. Keeping one size for the whole
                        # generation matters more: pulling this cell alone below its
                        # neighbours is what made one crown render at two sizes.
                        floor_candidate = max(
                            rail_size, _DESCENDANT_NAME_FLOOR_MM
                        )
                        generation_floor = generation_name_sizes.get(depth)
                        if generation_floor is not None:
                            floor_candidate = max(
                                floor_candidate,
                                min(_DESCENDANT_NAME_FLOOR_MM, generation_floor),
                            )
                        child_size = spouse_size = max(
                            child_size, spouse_size, floor_candidate
                        )
                        rail_size = child_size
                        child_offset, spouse_offset = _couple_line_offsets(
                            block_mid_angle,
                            rail_size * _COUPLE_RAIL_OFFSET_EM,
                        )
                        child_x, child_y = _tangent_offset(
                            base_x, base_y, block_mid_angle, child_offset
                        )
                        spouse_x, spouse_y = _tangent_offset(
                            base_x, base_y, block_mid_angle, spouse_offset
                        )
                        rail_date_size = _generation_date_size(
                            depth, min(child_size, spouse_size)
                        )
                        if rail_date_size <= 0.0:
                            rail_date_size = min(child_size, spouse_size)
                        _emit_rail_pair(
                            child_x,
                            child_y,
                            rotation,
                            block_child_label,
                            block_child_dates,
                            size=child_size,
                            date_size=rail_date_size,
                            lane_width=rail_lane_width,
                        )
                        _emit_rail_pair(
                            spouse_x,
                            spouse_y,
                            rotation,
                            f"\u00d7 {block_spouse}",
                            block_spouse_dates,
                            size=spouse_size,
                            date_size=rail_date_size,
                            lane_width=rail_lane_width,
                        )
                    else:
                        fitted_name, name_size, name_width = _fit_generation_name(
                            block_child_label,
                            depth,
                            target_size=name_target,
                            minimum_size=name_minimum,
                            max_width=text_width,
                        )
                        date_target = _generation_date_size(depth, name_size)
                        date_fit, date_size, date_width = _fit_text_to_width(
                            child_dates,
                            target_size=date_target,
                            minimum_size=date_target,
                            max_width=text_width,
                            allow_ellipsis=False,
                        )
                        # Issue #109: singleton dates use one radial rail from
                        # Gen2 onward. A singleton therefore spends angular room
                        # on one glyph box while its date consumes radial length,
                        # leaving the two-rail budget to actual couples.
                        if depth >= 2 and fitted_name and date_fit:
                            name_width = estimate_text_width(fitted_name, name_size)
                            dates_width = estimate_text_width(date_fit, date_size)
                            gap = name_size * 0.35
                            total = name_width + gap + dates_width
                            if total > text_width:
                                if depth >= 3:
                                    # Deep singletons keep the historical
                                    # compact form: their sector cannot host the
                                    # parallel date lane either, so only the
                                    # name is emitted.
                                    if not measure_only:
                                        all_children.append(SceneText(
                                            x=base_x,
                                            y=base_y,
                                            content=fitted_name,
                                            font_size=name_size,
                                            fill=TEXT_DARK,
                                            anchor="middle",
                                            rotation=rotation,
                                            max_width=text_width,
                                        ))
                                    return
                                # A Gen2 name that leaves no radial room for its
                                # dates falls through to the parallel date lane
                                # below. The rail is the preferred compact form,
                                # not a licence to drop known dates: the lane is
                                # already guarded by its own angular capacity.
                                show_radial_rail = False
                            else:
                                show_radial_rail = True
                            if show_radial_rail:
                                if not measure_only:
                                    name_offset = -total / 2.0 + name_width / 2.0
                                    date_offset = total / 2.0 - dates_width / 2.0
                                    rail_angle = math.radians(rotation)
                                    axis_x, axis_y = math.cos(rail_angle), math.sin(rail_angle)
                                    name_x = base_x + axis_x * name_offset
                                    name_y = base_y + axis_y * name_offset
                                    all_children.append(SceneText(
                                        x=name_x,
                                        y=name_y,
                                        content=fitted_name,
                                        font_size=name_size,
                                        fill=TEXT_DARK,
                                        anchor="middle",
                                        rotation=rotation,
                                        max_width=text_width,
                                    ))
                                    date_x = base_x + axis_x * date_offset
                                    date_y = base_y + axis_y * date_offset
                                    all_children.append(SceneText(
                                        x=date_x,
                                        y=date_y,
                                        content=date_fit,
                                        font_size=date_size,
                                        fill=(
                                            SOURCE_OK_DATE_FILL
                                            if _date_source_ok(branch.person.handle)
                                            else TEXT_GREY
                                        ),
                                        anchor="middle",
                                        rotation=rotation,
                                        max_width=text_width,
                                    ))
                                return
                        show_date_lane = bool(
                            date_fit
                            and date_target > 0.0
                            and angular_capacity >= (name_size + date_size) * 1.18
                        )
                        lane_offset = max(name_size, date_size) * 0.58 if show_date_lane else 0.0
                        if fitted_name:
                            name_x, name_y = _tangent_offset(
                                base_x, base_y, block_mid_angle, -lane_offset
                            )
                            if not measure_only:
                                all_children.append(SceneText(
                                    x=name_x,
                                    y=name_y,
                                    content=fitted_name,
                                    font_size=name_size,
                                    fill=TEXT_DARK,
                                    anchor="middle",
                                    rotation=rotation,
                                    max_width=name_width,
                                ))
                        if show_date_lane:
                            date_x, date_y = _tangent_offset(
                                base_x, base_y, block_mid_angle, lane_offset
                            )
                            if not measure_only:
                                all_children.append(SceneText(
                                    x=date_x,
                                    y=date_y,
                                    content=date_fit,
                                    font_size=_generation_date_size(depth, name_size),
                                    fill=(
                                        SOURCE_OK_DATE_FILL
                                        if _date_source_ok(branch.person.handle)
                                        else TEXT_GREY
                                    ),
                                    anchor="middle",
                                    rotation=rotation,
                                    max_width=date_width,
                                ))

                if union_cells:
                    for cell in union_cells:
                        cell_child_label, entry = _union_cell_content(cell.union_index)
                        _render_intermediate_block(
                            cell.start_angle + cell.sweep_angle / 2.0,
                            cell.sweep_angle,
                            cell_child_label,
                            entry[2] if entry else "",
                            child_dates,
                            (
                                _date_label(entry[0])
                                if entry and dates_lookup is not None
                                else ""
                            ),
                        )
                else:
                    _render_intermediate_block(
                        mid_angle,
                        alloc_sweep,
                        child_label,
                        spouse_display_name,
                        child_dates,
                        spouse_dates,
                    )
        elif child_label:
            if depth == 1:
                # Keep direct-child labels outside the opaque center node;
                # cap the clearance so compact paper sizes stay in the ring.
                label_r = max(
                    gen_inner + ring_width * 0.50,
                    canvas.center_radius_mm
                    + min(
                        _DESCENDANT_FIRST_GEN_LINE_GAP_MM,
                        max(gen_outer - canvas.center_radius_mm, 0.0) * 0.50,
                    ),
                )
                font_size = outer_r * (12 / 600)
                label_font_capacity = None
                if med_border_r > 0.5:
                    medallion_radial_extent = (
                        math.hypot(med_r_pos, pair_offset)
                        + med_border_r * 1.1
                    )
                    label_font_capacity = max(
                        0.0,
                        gen_outer
                        - _RING_GAP_MM
                        - _MEDALLION_EDGE_CLEARANCE_MM
                        - medallion_radial_extent,
                    )
                    font_size = max(
                        font_size,
                        min(4.0, label_font_capacity),
                    )
                    label_r = max(
                        label_r,
                        medallion_radial_extent
                        + _MEDALLION_EDGE_CLEARANCE_MM
                        + font_size * 0.50,
                    )
                    label_r = min(
                        label_r,
                        gen_outer - _RING_GAP_MM - font_size * 0.50,
                    )
                radial_text_capacity = max(
                    0.0,
                    2.0
                    * min(
                        label_r - canvas.center_radius_mm,
                        gen_outer - label_r,
                    )
                    - 2.0 * _RING_GAP_MM,
                )
                couple_minimum_size = min(4.0, radial_text_capacity)
                if label_font_capacity is not None:
                    couple_minimum_size = min(
                        couple_minimum_size,
                        label_font_capacity,
                    )
                child_dates = (
                    _date_label(branch.person.handle)
                    if dates_lookup is not None and branch.person
                    else ""
                )
                if union_cells:
                    cell_specs = []
                    for cell in union_cells:
                        cell_child_label, entry = _union_cell_content(cell.union_index)
                        cell_specs.append((
                            cell.start_angle,
                            cell.sweep_angle,
                            entry,
                            cell_child_label,
                        ))
                else:
                    cell_specs = [(alloc_start, alloc_sweep, None, child_label)]
                for cell_start, cell_sweep, cell_entry, cell_child_label in cell_specs:
                    cell_spouse = (
                        cell_entry[2]
                        if cell_entry
                        else ("" if union_cells else spouse_display_name)
                    )
                    couple_label = (
                        f"{cell_child_label} × {cell_spouse}"
                        if cell_spouse
                        else cell_child_label
                    )
                    couple_width = max(
                        0.0,
                        label_r
                        * math.radians(max(cell_sweep - 1.0, 0.0))
                        - 2.0,
                    )
                    if cell_spouse:
                        fitted_couple, fitted_size, fitted_width = _fit_generation_couple(
                            cell_child_label,
                            cell_spouse,
                            depth,
                            target_size=font_size,
                            minimum_size=couple_minimum_size,
                            max_width=couple_width,
                        )
                    else:
                        fitted_couple, fitted_size, fitted_width = _fit_generation_name(
                            cell_child_label,
                            depth,
                            target_size=font_size,
                            minimum_size=couple_minimum_size,
                            max_width=couple_width,
                        )
                    if not measure_only:
                        all_children.append(ScenePathText(
                            path=_arc_text_path(
                                cx, cy, label_r,
                                cell_start, cell_start + cell_sweep,
                                lower=True,
                            ),
                            content=fitted_couple,
                            font_size=fitted_size,
                            fill=TEXT_DARK,
                            max_width=fitted_width,
                        ))
                    generation_date_size = _generation_date_size(depth, fitted_size)
                    if (
                        child_dates
                        and not measure_only
                        and generation_date_size > 0.0
                    ):
                        date_radius = gen_inner + ring_width * 0.68
                        all_children.append(ScenePathText(
                            path=_arc_text_path(
                                cx,
                                cy,
                                date_radius,
                                cell_start, cell_start + cell_sweep,
                                lower=True,
                            ),
                            content=child_dates,
                            font_size=generation_date_size,
                            fill=(
                                SOURCE_OK_DATE_FILL
                                if _date_source_ok(branch.person.handle)
                                else TEXT_GREY
                            ),
                            max_width=_ancestor_arc_text_capacity(
                                text_radius=date_radius,
                                sweep_angle=cell_sweep,
                            ),
                        ))
                    if cell_spouse:
                        spouse_dates = ""
                        if dates_lookup is not None:
                            if cell_entry:
                                date_label = _date_label(cell_entry[0])
                                spouse_dates = date_label
                            elif not union_cells:
                                spouse_date_parts = [
                                    _date_label(handle)
                                    for handle, _raw, _short_name in spouse_entries
                                ]
                                spouse_dates = " / ".join(
                                    date for date in spouse_date_parts if date
                                )
                        if (
                            spouse_dates
                            and not measure_only
                            and generation_date_size > 0.0
                        ):
                            spouse_date_radius = gen_inner + ring_width * 0.84
                            all_children.append(ScenePathText(
                                path=_arc_text_path(
                                    cx,
                                    cy,
                                    spouse_date_radius,
                                    cell_start, cell_start + cell_sweep,
                                    lower=True,
                                ),
                                content=spouse_dates,
                                font_size=generation_date_size,
                                fill=(
                                    SOURCE_OK_DATE_FILL
                                    if (
                                        cell_entry
                                        and _date_source_ok(cell_entry[0])
                                    )
                                    else TEXT_GREY
                                ),
                                max_width=_ancestor_arc_text_capacity(
                                    text_radius=spouse_date_radius,
                                    sweep_angle=cell_sweep,
                                ),
                            ))

        # Place children within the allocated sweep. Reuse the same deep-demand
        # allocator as the capacity pass so geometry and rendering stay aligned.
        if branch.children:
            union_allocations = _allocate_descendant_union_groups(
                branch,
                start_angle=alloc_start,
                total_sweep=alloc_sweep,
                include_empty=True,
                reverse_display=True,
                text_demands=union_text_demands.get(branch.position_id),
                angular_budgets=angular_budgets,
            )
            for union_allocation in union_allocations:
                display_children = tuple(reversed(union_allocation.children))
                child_allocs = _allocate_descendant_branches_by_demand(
                    display_children,
                    start_angle=union_allocation.start_angle,
                    total_sweep=union_allocation.sweep_angle,
                    angular_budgets=angular_budgets,
                )
                source_child_allocs = tuple(reversed(child_allocs))
                for child, child_alloc in zip(
                    union_allocation.children,
                    source_child_allocs,
                ):
                    _place_branch(
                        child,
                        child_alloc.start_angle,
                        child_alloc.sweep_angle,
                        depth + 1,
                        branch_index,
                    )

            # Union boundaries and the couple labels already identify each
            # marriage cell. Do not repeat the family Gramps ID and spouse
            # name in a second header lane below the child ring.

        # The extraction deliberately keeps the child handles of the final
        # displayed generation even though their branches are not materialized.
        # Use that metadata to signal that the visible descendant continues.
        # Multi-union people get one marker per union cell, so a continuation
        # cannot be mistaken for a neighboring spouse's branch.
        if depth == displayed_generation_limit:
            # The marriage band starts at the ring's outer edge and reaches
            # past it, so anchor the continuation marker at the band's outer
            # radius when the band was emitted; otherwise keep the ring edge.
            dot_anchor = marriage_band[1] if marriage_band else gen_outer
            if union_cells:
                for cell in union_cells:
                    if (
                        0 <= cell.union_index < len(branch.unions)
                        and branch.unions[cell.union_index].child_handles
                    ):
                        _emit_continuation_dots(
                            cell.start_angle,
                            cell.sweep_angle,
                            dot_anchor,
                        )
            elif (
                len(branch.unions) == 1
                and branch.unions[0].child_handles
            ):
                _emit_continuation_dots(
                    alloc_start,
                    alloc_sweep,
                    dot_anchor,
                )

    # Measure every name once so the smallest fitting size becomes the
    # generation-wide contract. The second pass then renders all names in that
    # generation with the same font size; the renderer may still apply the
    # physical width constraint without changing the hierarchy.
    # Direct-child order is the palette order; recursive unions must not reserve
    # additional colors before the next central child is visited.
    for source_index, (branch, alloc) in enumerate(
        zip(branches, source_allocations)
    ):
        _place_branch(
            branch,
            alloc.start_angle,
            alloc.sweep_angle,
            1,
            source_index,
        )
    # Issue #85: the shared size of a generation must never be below the name
    # readability floor. `min(candidates)` is only sound while every candidate is
    # itself admissible: the reporter's PDF renders one crown at 1.76 mm AND
    # 2.00 mm because a fitting path measured below the floor and this `min`
    # adopted it, dragging the whole ring down with it. Clamping the aggregate
    # makes that impossible however a candidate was produced.
    generation_name_sizes = {
        depth: max(min(sizes), _DESCENDANT_NAME_FLOOR_MM)
        for depth, sizes in name_size_candidates.items()
        if sizes
    }
    # Descendant typography is a depth hierarchy, not a set of independent
    # target caps. A crowded G3 can be measured below the nominal G4 target;
    # never let a deeper crown then become visually larger than the preceding
    # one (issue #96). Keep the measured degradation, but propagate it outward.
    previous_name_size: float | None = None
    for depth in sorted(generation_name_sizes):
        current_size = generation_name_sizes[depth]
        if previous_name_size is not None:
            current_size = min(current_size, previous_name_size)
            generation_name_sizes[depth] = current_size
        previous_name_size = current_size
    generation_date_sizes = {
        depth: _descendant_date_font_size(name_size)
        for depth, name_size in generation_name_sizes.items()
    }
    # One marriage font size per generation: the smallest measured sector fit
    # becomes the shared render size for every marriage of that ring. Issue
    # #56: a marriage label must never be larger than the individuals it
    # concerns, so the shared size is also capped by the generation's name
    # size — dense name rings no longer let the marriage band outshine them.
    generation_marriage_sizes = {
        depth: min(
            min(sizes),
            generation_name_sizes.get(depth, min(sizes)),
        )
        for depth, sizes in marriage_size_candidates.items()
        if sizes
    }
    # A generation with only sectors below the absolute date floor has no
    # measurement candidate, but its render pass still needs a ceiling so the
    # local shrink fallback can attempt the smallest honest label. Use the
    # generation's name size as the same issue-#56 cap; generations without a
    # marriage simply ignore the seeded entry.
    if show_descendant_marriages:
        for depth in range(1, max_gen + 1):
            generation_marriage_sizes.setdefault(
                depth,
                generation_name_sizes.get(depth, _DESCENDANT_MARRIAGE_FLOOR_MM),
            )
    measure_only = False
    all_children = []
    for source_index, (branch, alloc) in enumerate(
        zip(branches, source_allocations)
    ):
        _place_branch(
            branch,
            alloc.start_angle,
            alloc.sweep_angle,
            1,
            source_index,
        )

    # The SVG backend renders circular arc labels as ordinary text at the arc
    # midpoint. Keep those labels above later-generation sectors: otherwise a
    # child ring can paint over the tangent ends of a first-generation label on
    # compact pages, making a complete identity look truncated.
    arc_labels = [node for node in all_children if isinstance(node, ScenePathText)]
    scene_geometry = [node for node in all_children if not isinstance(node, ScenePathText)]
    return SceneNode(children=tuple(scene_geometry + arc_labels))