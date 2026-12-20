import unittest

try:
    from gramps.gen.lib import Date, Event, EventRef, EventType, Family, FamilyRelType
    from TwoWayFanChart.facts import extract_union
    from TwoWayFanChart.model import DescendantBranch, PersonNode, UnionBranch, VisibilityState
    from TwoWayFanChart.pipeline import (
        _ancestor_marriage_label,
        _descendant_marriage_labels,
        _marriage_label,
    )
except ModuleNotFoundError:  # pragma: no cover - exercised in CI with Gramps
    Date = None
    EventType = None
    extract_union = None
    VisibilityState = None
    _ancestor_marriage_label = None
    _marriage_label = None


class FakeDate:
    def is_valid(self):
        return True

    def get_year(self):
        return 1899

    def get_modifier(self):
        return Date.MOD_NONE

    def get_quality(self):
        return Date.QUAL_NONE

    def is_compound(self):
        return False


class FakeEventRef:
    def __init__(self, handle):
        self.handle = handle

    def get_reference_handle(self):
        return self.handle


class FakeEvent:
    def __init__(self, handle, private, *, place_handle=None):
        self.handle = handle
        self.private = private
        self.place_handle = place_handle

    def get_type(self):
        return EventType.MARRIAGE

    def get_handle(self):
        return self.handle

    def get_privacy(self):
        return self.private

    def get_date_object(self):
        return FakeDate()

    def get_place_handle(self):
        return self.place_handle

    def get_description(self):
        return ""


class FakeFamily:
    def __init__(self, event, *, private=False):
        self.event = event
        self.private = private

    def get_father_handle(self):
        return "father"

    def get_mother_handle(self):
        return "mother"

    def get_relationship(self):
        return FamilyRelType.MARRIED

    def get_privacy(self):
        return self.private

    def get_event_ref_list(self):
        return [FakeEventRef(self.event.handle)]


class FakePlace:
    def __init__(self, private, *, parents=()):
        self.private = private
        self.parents = parents

    def get_privacy(self):
        return self.private

    def get_placeref_list(self):
        return [type("PlaceRef", (), {"ref": handle})() for handle in self.parents]


class FakeDatabase:
    def __init__(self, event, *, family=None, place=None, places=None):
        self.event = event
        self.family = family
        self.place = place
        self.places = {"place-1": place, **(places or {})}

    def get_event_from_handle(self, handle):
        return self.event if self.event and handle == self.event.handle else None

    def get_family_from_handle(self, handle):
        return self.family if handle == "family-1" else None

    def get_place_from_handle(self, handle):
        return self.places.get(handle)


class PrivateMarriageTests(unittest.TestCase):
    @unittest.skipUnless(EventType is not None, "Gramps is not installed")
    def test_private_marriage_is_filtered_when_private_facts_are_disabled(self):
        event = FakeEvent("marriage-1", private=True)
        family = FakeFamily(event)
        database = FakeDatabase(event)
        displayer = type(
            "Displayer",
            (),
            {"display_event": lambda _self, _database, _event: "Lyon"},
        )()

        self.assertIsNone(
            extract_union(
                database,
                family,
                "years",
                "gramps",
                displayer=displayer,
                include_private=False,
            )
        )
        self.assertIsNotNone(
            extract_union(
                database,
                family,
                "years",
                "gramps",
                displayer=displayer,
                include_private=True,
            )
        )

    @unittest.skipUnless(EventType is not None, "Gramps is not installed")
    def test_private_marriage_place_is_omitted_when_private_facts_are_disabled(self):
        event = FakeEvent("marriage-1", private=False, place_handle="place-1")
        family = FakeFamily(event)
        database = FakeDatabase(event, place=FakePlace(private=True))
        displayer = type(
            "Displayer",
            (),
            {"display_event": lambda _self, _database, _event: "Secret locality"},
        )()

        fact = extract_union(
            database,
            family,
            "years",
            "gramps",
            displayer=displayer,
            include_private=False,
        )

        self.assertIsNotNone(fact)
        self.assertEqual(fact.place, "")

    @unittest.skipUnless(EventType is not None, "Gramps is not installed")
    def test_private_ancestor_place_is_omitted_when_direct_place_is_public(self):
        event = FakeEvent("marriage-1", private=False, place_handle="place-1")
        family = FakeFamily(event)
        direct_place = FakePlace(False, parents=("place-parent",))
        parent_place = FakePlace(True)
        database = FakeDatabase(
            event,
            family=family,
            place=direct_place,
            places={"place-parent": parent_place},
        )
        displayer = type(
            "Displayer",
            (),
            {"display_event": lambda _self, _database, _event: "Secret hierarchy"},
        )()

        fact = extract_union(
            database,
            family,
            "years",
            "gramps",
            displayer=displayer,
            include_private=False,
        )

        self.assertIsNotNone(fact)
        self.assertEqual(fact.place, "")

    @unittest.skipUnless(
        _ancestor_marriage_label is not None,
        "Gramps is not installed",
    )
    def test_private_family_is_filtered_before_rendering_public_marriage_event(self):
        event = FakeEvent("marriage-1", private=False)
        family = FakeFamily(event, private=True)
        database = FakeDatabase(event, family=family)

        label = _ancestor_marriage_label(
            database,
            "family-1",
            lambda _handle: (object(), VisibilityState.VISIBLE),
            include_private=False,
        )

        self.assertEqual(label, "")

    @unittest.skipUnless(_marriage_label is not None, "Gramps is not installed")
    def test_central_marriage_label_uses_the_same_privacy_gate(self):
        event = FakeEvent("marriage-1", private=False)
        family = FakeFamily(event, private=False)
        database = FakeDatabase(event, family=family)

        label = _marriage_label(
            database,
            "family-1",
            lambda _handle: (object(), VisibilityState.VISIBLE),
            include_private=False,
        )

        self.assertEqual(label, "⚭ 1899")


@unittest.skipUnless(EventType is not None, "Gramps is not installed")
class UnionSymbolTests(unittest.TestCase):
    def assert_labels(self, relation, expected, *, event_type=None, year=None,
                      event_private=False, family_private=False, masked=False):
        family = Family()
        family.set_relationship(relation)
        family.set_father_handle("father")
        family.set_mother_handle("mother")
        family.set_privacy(family_private)
        event = None
        if event_type is not None:
            event = Event()
            event.handle = "event-1"
            event.set_type(event_type)
            event.set_privacy(event_private)
            if year is not None:
                event.get_date_object().set_year(year)
            ref = EventRef()
            ref.ref = event.handle
            family.add_event_ref(ref)
        database = FakeDatabase(event, family=family)

        def visibility(handle):
            return None, (
                VisibilityState.MASKED if masked and handle == "mother"
                else VisibilityState.VISIBLE
            )

        for label in (_marriage_label, _ancestor_marriage_label):
            self.assertEqual(label(database, "family-1", visibility,
                                   include_private=False), expected)
        branch = DescendantBranch(
            "desc-0", PersonNode("father", "I1"), 1,
            (UnionBranch("family-1", "mother", (), ()),), (),
        )
        self.assertEqual(
            _descendant_marriage_labels(database, (branch,), visibility,
                                        include_private=False),
            {"family-1": (expected, expected, False)} if expected else {},
        )

    def test_registered_marriage_without_event_or_date(self):
        self.assert_labels(FamilyRelType.MARRIED, "⚭")
        self.assert_labels(FamilyRelType.MARRIED, "⚭", event_type=EventType.MARRIAGE)

    def test_non_married_or_unknown_never_get_marriage_symbol(self):
        self.assert_labels(FamilyRelType.UNKNOWN, "")
        self.assert_labels(FamilyRelType.UNMARRIED, "", event_type=EventType.MARRIAGE,
                           year=1899)

    def test_divorce_is_independent_of_relationship_type_and_date(self):
        self.assert_labels(FamilyRelType.UNKNOWN, "⚮", event_type=EventType.DIVORCE)
        self.assert_labels(FamilyRelType.MARRIED, "⚭ ⚮", event_type=EventType.DIVORCE,
                           year=1902)

    def test_private_events_and_hidden_families_do_not_expose_divorce(self):
        for restriction in ("event_private", "family_private", "masked"):
            with self.subTest(restriction=restriction):
                self.assert_labels(FamilyRelType.UNKNOWN, "", event_type=EventType.DIVORCE,
                                   **{restriction: True})
        self.assert_labels(FamilyRelType.MARRIED, "⚭", event_type=EventType.MARRIAGE,
                           year=1899, event_private=True)


if __name__ == "__main__":
    unittest.main()
