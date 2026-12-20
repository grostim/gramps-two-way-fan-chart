"""Exercise union symbols through the full report on an isolated Gramps tree."""

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

try:
    from gramps.gen.db import DbTxn
    from gramps.gen.db.utils import make_database
    from gramps.gen.lib import ChildRef, Event, EventRef, EventType, Family, FamilyRelType, Person
except ModuleNotFoundError:  # pragma: no cover - Gramps is installed in CI
    make_database = None

from TwoWayFanChart.config import ChartConfig


def render_union_chart(workdir):
    from TwoWayFanChart.pipeline import generate_report

    db = make_database("sqlite")
    tree = workdir / "tree"
    tree.mkdir()
    db.load(str(tree), None)
    try:
        with DbTxn("Synthetic union chart", db) as txn:
            def person(first_name):
                record = Person()
                record.get_primary_name().set_first_name(first_name)
                db.add_person(record, txn)
                return record

            def family(father, mother, relationship, *, children=(), events=()):
                record = Family()
                record.set_relationship(relationship)
                record.set_father_handle(father.handle)
                record.set_mother_handle(mother.handle)
                for event_type, year in events:
                    event = Event()
                    event.set_type(event_type)
                    if year is not None:
                        event.get_date_object().set_year(year)
                    ref = EventRef()
                    ref.ref = db.add_event(event, txn)
                    record.add_event_ref(ref)
                for child in children:
                    ref = ChildRef()
                    ref.ref = child.handle
                    record.add_child_ref(ref)
                db.add_family(record, txn)
                for parent in (father, mother):
                    parent.add_family_handle(record.handle)
                    db.commit_person(parent, txn)
                for child in children:
                    child.add_parent_family_handle(record.handle)
                    db.commit_person(child, txn)
                return record

            central_partner = person("Camille")
            child, other_child = person("Claude"), person("Lou")
            center = family(
                central_partner, person("Dominique"), FamilyRelType.MARRIED,
                children=(child, other_child),
            )
            family(
                person("Alix"), person("Sacha"), FamilyRelType.MARRIED,
                children=(central_partner,),
                events=((EventType.MARRIAGE, 1900), (EventType.DIVORCE, None)),
            )
            family(child, person("Maël"), FamilyRelType.UNKNOWN,
                   events=((EventType.DIVORCE, None),))
            family(other_child, person("Charlie"), FamilyRelType.UNMARRIED)

        config = ChartConfig().with_changes(
            center_family=center.gramps_id, ancestor_generations=1,
            descendant_generations=1, show_portraits=False, include_private=False,
        )
        output = workdir / "union-symbols.svg"
        generate_report(config=config, output_path=output,
                        center_family_handle=center.gramps_id, db=db)
        return output
    finally:
        db.close()


def read_union_labels(output):
    root = ET.parse(output).getroot()
    assert root.attrib.get("viewBox")
    labels = ["".join(text.itertext()).strip() for text in root.findall(".//{*}text")]
    return sorted(label for label in labels if "⚭" in label or "⚮" in label)


@unittest.skipUnless(make_database is not None, "Gramps is not installed")
class UnionSymbolReportTests(unittest.TestCase):
    def test_svg_renders_center_ancestor_and_descendant_union_symbols(self):
        with tempfile.TemporaryDirectory() as workdir:
            output = render_union_chart(Path(workdir))
            self.assertEqual(read_union_labels(output), ["⚭", "⚭ 1900 ⚮", "⚮"])
