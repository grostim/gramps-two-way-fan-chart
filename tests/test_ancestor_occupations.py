# SPDX-License-Identifier: GPL-3.0-or-later
import math
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from gramps.gen.lib import Date, Event, EventRef, EventRoleType, EventType, Person

from TwoWayFanChart import facts, layout, pipeline
from TwoWayFanChart.config import ChartConfig, PrivacyMode
from TwoWayFanChart.geometry import Orientation, PaperRegion, PaperSize
from TwoWayFanChart.model import (
    AncestorSlot, ChartGraph, PersonNode, SceneSector, SceneText, estimate_text_width,
)
from TwoWayFanChart.privacy import PersonPrivacyFacts
from TwoWayFanChart.render_svg import _render_text


class Trades(unittest.TestCase):
    def setUp(self):
        self.person = Person()
        self.events = {}
        self.db = SimpleNamespace(
            get_person_from_handle=lambda _: self.person,
            get_event_from_handle=self.events.get,
            get_family_from_handle=lambda _: None,
        )

    def add(self, name, year=None, *, private=False, hidden_ref=False, witness=False):
        event = Event()
        handle = str(len(self.events))
        self.events[handle] = event
        event.set_handle(handle)
        event.set_type(EventType.OCCUPATION)
        event.set_description(name)
        event.set_privacy(private)
        if year:
            event.set_date_object(Date(year))
        ref = EventRef()
        ref.set_reference_handle(handle)
        ref.set_privacy(hidden_ref)
        if witness:
            ref.set_role(EventRoleType.WITNESS)
        self.person.add_event_ref(ref)

    def labels(self, limit=2, count=False, width=100):
        jobs = facts.ancestor_occupations(self.db, self.person, include_private=False)
        return layout._occupation_label(jobs, limit, count, 3, width)

    def test_select_by_distinct_dates_display_chronologically(self):
        self.add(' Retraité ', 1900)
        self.add('Épicier', 1881)
        self.add('  Tisseur ', 1845)
        self.add('ÉPICIER', 1881)
        self.add('Maître   verrier', 1867)
        self.add('maître verrier', 1868)
        self.add('TISSEUR', 1848)
        self.add('tisseur', 1850)
        self.assertEqual(self.labels(1, True), 'Tisseur +2')
        self.assertEqual(self.labels(2), 'Tisseur · Maître verrier')
        self.assertEqual(self.labels(3, True), 'Tisseur · Maître verrier · Épicier')

    def test_repeated_undated_and_filtered_events(self):
        self.add('')
        self.add('Secret', 1890, private=True)
        self.add('Hidden', hidden_ref=True)
        self.add('Witness', witness=True)
        self.assertEqual(self.labels(count=True), '')
        self.add('Modiste')
        self.add('modiste')
        self.add('Couturière', 1870)
        self.assertEqual(self.labels(count=True), 'Couturière · Modiste')

    def test_fitting_prefers_complete_words_and_never_just_a_count(self):
        self.add('Constructeur de machines à vapeur', 1850)
        self.assertEqual(self.labels(width=1), '')
        self.assertEqual(self.labels(width=28), 'Constructeur…')
        self.add('Potier', 1870)
        self.assertEqual(self.labels(width=17, count=True), 'Potier +1')
        self.assertEqual(self.labels(width=12, count=True), 'Potier')

    def test_pipeline_visibility_and_opt_in(self):
        self.add('Tisserand', 1835)
        self.add('Secret', 1866, private=True)
        person = PersonNode('p', 'I1')
        graph = ChartGraph('f', (None, None), (AncestorSlot('ancestor-a-1-0', 1, 0, 'a', person),), (), ())
        config = ChartConfig(ancestor_generations=1, descendant_generations=0,
                             show_portraits=False, privacy_mode=PrivacyMode.PUBLICATION_SAFE)
        with (
            patch.object(pipeline, 'extract_chart_graph', return_value=graph),
            patch.object(pipeline, 'privacy_facts_from_gramps') as privacy,
            patch.object(pipeline, '_public_name', return_value='Martin'),
            patch.object(pipeline, '_public_dates', return_value='1810–1872'),
            patch.object(pipeline, 'ancestor_occupations', wraps=facts.ancestor_occupations) as read,
        ):
            privacy.return_value = PersonPrivacyFacts(is_private=False, is_living=False)
            before = pipeline._build_scene(config, self.db, 'f')[1]
            read.assert_not_called()
            config = config.with_changes(show_ancestor_occupations=True, show_occupation_count=True)
            after = pipeline._build_scene(config, self.db, 'f')[1]
            read.assert_called_once()
            self.assertEqual([x.content for x in after.children if getattr(x, 'italic', False)], ['Tisserand'])
            self.assertEqual(tuple(x for x in after.children if not getattr(x, 'italic', False)), before.children)
            for private, living in [(True, False), (False, True)]:
                privacy.return_value = PersonPrivacyFacts(is_private=private, is_living=living)
                self.assertNotIn('Tisserand', str(pipeline._build_scene(config, self.db, 'f')))
            for mode in (0, 1, 2, 3):
                restricted = config.with_changes(privacy_mode=PrivacyMode.INCLUDE_ALL,
                                                 living_people_mode=mode)
                self.assertNotIn('Tisserand', str(pipeline._build_scene(restricted, self.db, 'f')))
            privacy.return_value = PersonPrivacyFacts(is_private=True, is_living=False)
            restricted = config.with_changes(privacy_mode=PrivacyMode.INCLUDE_ALL, include_private=False)
            self.assertNotIn('Tisserand', str(pipeline._build_scene(restricted, self.db, 'f')))
            read.assert_called_once()

    def test_containment_on_both_sides_at_every_depth(self):
        self.add('Charpentier de marine & constructeur de bateaux à vapeur')
        jobs = facts.ancestor_occupations(self.db, self.person, include_private=True)
        for paper in (PaperSize.A0, PaperSize.A4):
            for n in range(1, 9):
                canvas = layout.calculate_canvas(PaperRegion(paper, Orientation.LANDSCAPE),
                                                 ancestor_generations=n, descendant_generations=1)
                slots = tuple((f'ancestor-{side}-{g}-{i}', 'Louis Martin', '1810–1872')
                              for g in range(1, n+1) for side in 'ab' for i in range(2**g))
                node = layout.layout_ancestors(canvas, slots, show_ancestor_marriages=True,
                                               occupations={s[0]: jobs for s in slots})
                seen = 0
                first = 0
                for item in node.children:
                    if isinstance(item, SceneSector):
                        sector = item
                    if not isinstance(item, SceneText) or not item.italic:
                        continue
                    seen += 1
                    if sector.sweep_angle == 43:
                        first += 1
                    self.assertIn('font-style="italic"', _render_text(item))
                    self.assertGreaterEqual(item.font_size, 2.0)
                    self.assertLessEqual(estimate_text_width(item.content, item.font_size), item.max_width)
                    angle = math.radians(item.rotation)
                    for u in (-item.max_width/2, item.max_width/2):
                        for v in (-item.font_size * .9, item.font_size * .25):
                            x = item.x-sector.cx + u*math.cos(angle)-v*math.sin(angle)
                            y = item.y-sector.cy + u*math.sin(angle)+v*math.cos(angle)
                            self.assertTrue(sector.inner_radius < math.hypot(x, y) < sector.outer_radius)
                            self.assertTrue(sector.start_angle < math.degrees(math.atan2(x, -y))
                                            < sector.start_angle + sector.sweep_angle)
                if paper == PaperSize.A0:
                    self.assertGreaterEqual(seen, 4)
                    self.assertEqual(first, 4, n)
                if paper == PaperSize.A4 and n == 8:
                    self.assertEqual(seen, 0)
