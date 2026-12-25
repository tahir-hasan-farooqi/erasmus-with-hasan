"""Automated unit, classifier, date extraction, diff-engine, schema, RSS & ICS tests for Erasmus with Hasan."""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import sys
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import sync_erasmus as se  # noqa: E402


class TestClassifierAndParsers(unittest.TestCase):
    def test_biotech_programme_classified_with_subdisciplines(self) -> None:
        prog = {
            "id": "101325655",
            "title": "EU-CONEXUS Joint Master Programme in Marine Biotechnology: Learning Community",
            "acronym": "JMPMB",
            "eacea_fields": ["Environmental and Geosciences (ENV)", "WATER"],
        }
        cls = se.classify_biology_relevance(prog)
        self.assertTrue(cls["is_relevant"])
        self.assertIn("Biotechnology", cls["subdisciplines"])
        self.assertIn("Marine & Ecology", cls["subdisciplines"])
        self.assertGreaterEqual(cls["score"], 10)

    def test_bioinformatics_from_website_description_detected(self) -> None:
        prog = {
            "id": "test-bioinfo",
            "title": "European Master in Data-Driven Health",
            "acronym": "DDH",
            "eacea_fields": ["Information Technology (IT)"],
        }
        cls = se.classify_biology_relevance(
            prog,
            extra_text="Focuses on bioinformatics, genomics, computational biology, and multi-omics precision medicine.",
        )
        self.assertTrue(cls["is_relevant"])
        self.assertIn("Bioinformatics & AI", cls["subdisciplines"])
        self.assertIn("Genetics & Molecular", cls["subdisciplines"])

    def test_non_biology_engineering_rejected(self) -> None:
        for title, fields in [
            ("Erasmus Mundus Master of Science in HVDC and Converter-based Power Systems Engineering", ["Information Science and Engineering (ENG)"]),
            ("Master of Science in Geospatial Technologies", ["Information Technology (IT)", "SPACE"]),
            ("Renewable Energy in the Marine environment", ["ENER", "Environmental and Geosciences (ENV)"]),
            ("European Master's in Sexology", ["Social Sciences and Humanities (SOC)"]),
        ]:
            cls = se.classify_biology_relevance({"title": title, "acronym": "", "eacea_fields": fields})
            self.assertFalse(cls["is_relevant"], f"Should reject non-biology programme: {title}")

    def test_date_extractor_distinguishes_scholarship_and_selffunded(self) -> None:
        sample = (
            "Applications for the 2027 intake are now open. The EMJM scholarship deadline is 15 January 2027 at 23:59 CET. "
            "Self-funded deadline for fee-paying candidates closes on April 30, 2027."
        )
        dates = se.extract_dates_from_text(sample, "https://example.eu/apply", 2026)
        by_kind = {d["kind"]: d["date"] for d in dates}
        self.assertEqual(by_kind.get("scholarship"), "2027-01-15")
        self.assertEqual(by_kind.get("self_funded"), "2027-04-30")

    def test_date_extractor_ranges_opening_timezone_and_noise_rejection(self) -> None:
        # Paired range + timezone (imAGEin / Europubhealth+ / EMJMDPHID patterns)
        t1 = (
            "The application period will be open from 6 January 2027 (12:01 AM, Paris Time) to "
            "6 March 2027 (12:00 PM, Paris Time). Last updated: January 22, 2026. "
            "Graduation ceremony took place on September 11, 2026."
        )
        d1 = se.extract_dates_from_text(t1, "https://example.eu/apply", 2026)
        by1 = {x["kind"]: x for x in d1}
        self.assertEqual(by1["opens"]["date"], "2027-01-06")
        self.assertEqual(by1["scholarship"]["date"], "2027-03-06")
        self.assertIn("Paris", by1["scholarship"].get("time", ""))
        self.assertNotIn("2026-01-22", [x["date"] for x in d1])
        self.assertNotIn("2026-09-11", [x["date"] for x in d1])

        # Partial year range ("October 1 to December 31, 2026")
        t2 = "The application period will be open from October 1 to December 31, 2026."
        d2 = {x["kind"]: x["date"] for x in se.extract_dates_from_text(t2, "https://example.eu", 2026)}
        self.assertEqual(d2.get("opens"), "2026-10-01")
        self.assertEqual(d2.get("scholarship"), "2026-12-31")

        # Paired ", or" scholarship vs self-funded clause (Europubhealth+)
        t3 = "Submit before 13:00 CET on 8 January 2027 for an Erasmus Mundus scholarship, or before 13:00 CET on 24 March 2027 if you are self-funded."
        d3 = {x["kind"]: x for x in se.extract_dates_from_text(t3, "https://example.eu", 2026)}
        self.assertEqual(d3["scholarship"]["date"], "2027-01-08")
        self.assertEqual(d3["scholarship"].get("time"), "13:00 CET")
        self.assertEqual(d3["self_funded"]["date"], "2027-03-24")

        # Multi-line opening + electronic submission + interviews row (BIOPHAM pattern)
        t4 = (
            "Opening: 1 November 2026 (00:00 Brussels time)\n"
            "Deadline for electronic submission: 1 February 2027 (23:59 Brussels time)\n"
            "Interviews: March 2027"
        )
        d4 = {x["kind"]: x for x in se.extract_dates_from_text(t4, "https://example.eu", 2026)}
        self.assertEqual(d4["opens"]["date"], "2026-11-01")
        self.assertEqual(d4["scholarship"]["date"], "2027-02-01")
        self.assertEqual(d4["scholarship"].get("time"), "23:59 Brussels time")

        # Paired 1st Call (scholarship) + 2nd Call (self-funded) ranges (JMPMB pattern)
        t5 = (
            "1st Call for Applications\n1 December 2026 – 31 January 2027\nErasmus Mundus scholarship available\n"
            "2nd Call for Applications\n1 February 2027 – 30 April 2027\nSelf-funded and tuition fee waiver"
        )
        d5 = {x["kind"]: x["date"] for x in se.extract_dates_from_text(t5, "https://example.eu", 2026)}
        self.assertEqual(d5.get("opens"), "2026-12-01")
        self.assertEqual(d5.get("scholarship"), "2027-01-31")
        self.assertEqual(d5.get("self_funded"), "2027-04-30")

        # Year-less deadlines inheriting explicit intake year (MAIA pattern)
        t6 = (
            "APPLICATIONS NOW OPEN\nFrom Nov. 24th 2026\n"
            "Erasmus+ scholarships\nApplication deadline: 19 February\n"
            "Self-funded\nOpen: 1 March\nApplication deadline: 30 April\nCourse start: September 2027"
        )
        d6 = {x["kind"]: x["date"] for x in se.extract_dates_from_text(t6, "https://example.eu", 2026)}
        self.assertEqual(d6.get("opens"), "2026-11-24")
        self.assertEqual(d6.get("scholarship"), "2027-02-19")
        self.assertEqual(d6.get("self_funded"), "2027-04-30")

        # HTML table row keeping date + label cell together (MemBioMed pattern)
        t7 = se.strip_html_structured(
            "<tr><td>December 1st, 2026</td><td>Opening of the Application Period</td></tr>"
            "<tr><td>February 28th, 2027</td><td>Application deadline for Partners Countries (11:59PM, Paris time)</td></tr>"
        )
        d7 = {x["kind"]: x for x in se.extract_dates_from_text(t7, "https://example.eu", 2026)}
        self.assertEqual(d7["scholarship"]["date"], "2027-02-28")
        self.assertEqual(d7["scholarship"].get("time"), "11:59PM, Paris time")

        # Paired "and <date>" scholarship vs self-funded sentence (MICROSCOM pattern)
        t8 = "The deadline is 15 March 2027 for Erasmus Mundus scholarship applicants and 15 May 2027 for self-funded applicants."
        d8 = {x["kind"]: x["date"] for x in se.extract_dates_from_text(t8, "https://example.eu", 2026)}
        self.assertEqual(d8.get("scholarship"), "2027-03-15")
        self.assertEqual(d8.get("self_funded"), "2027-05-15")

    def test_diff_engine_detects_added_removed_and_deadline_change(self) -> None:
        old = [
            {"id": "1", "acronym": "BIO1", "title": "Bio One", "website": "https://a.eu", "scholarship_deadline": "2027-01-15", "selffunded_deadline": None, "selection_year": 2025, "countries": ["Italy"], "funding": {"status": "check_website", "label": "Check"}},
            {"id": "2", "acronym": "BIO2", "title": "Bio Two", "website": "https://b.eu", "scholarship_deadline": None, "selffunded_deadline": None, "selection_year": 2020, "countries": ["France"], "funding": {"status": "check_website", "label": "Check"}},
        ]
        new = [
            {"id": "1", "acronym": "BIO1", "title": "Bio One", "website": "https://a.eu", "scholarship_deadline": "2027-01-31", "selffunded_deadline": None, "selection_year": 2025, "countries": ["Italy"], "funding": {"status": "check_website", "label": "Check"}},
            {"id": "3", "acronym": "BIO3", "title": "Bio Three", "website": "https://c.eu", "scholarship_deadline": None, "selffunded_deadline": None, "selection_year": 2026, "countries": ["Germany"], "subdisciplines": ["Biotechnology"], "funding": {"status": "check_website", "label": "Check"}},
        ]
        events = se.compute_diff(old, new, "2026-12-25T15:00:00Z")
        types = {e["type"] for e in events}
        self.assertEqual(types, {"ADDED", "REMOVED", "DEADLINE_UPDATED"})

    def test_catalogue_html_card_parser(self) -> None:
        snippet = (
            '<article class="ecl-card"><div class="ecl-content-block__title">'
            '<a href="https://www.jmpmb.eu/" data-ecl-title-link><span class="ecl-link__label">Marine Biotechnology</span></a>'
            '</div><div class="ecl-content-block__description"><p>JMPMB - Project overview<br>'
            '<a href="https://erasmus-plus.ec.europa.eu/projects/search/details/101325655">link</a></p></div></article>'
        )
        cards = se.parse_catalogue_cards(snippet)
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["id"], "101325655")
        self.assertEqual(cards[0]["acronym"], "JMPMB")
        self.assertEqual(cards[0]["website"], "https://www.jmpmb.eu/")


class TestLiveSyncedArtifacts(unittest.TestCase):
    def test_synced_json_datasets_valid_and_populated(self) -> None:
        bio_path = ROOT / "data" / "biotech_programmes.json"
        all_path = ROOT / "data" / "all_catalogue.json"
        stats_path = ROOT / "data" / "stats.json"
        chg_path = ROOT / "data" / "changelog.json"

        bio = json.loads(bio_path.read_text(encoding="utf-8"))
        all_cat = json.loads(all_path.read_text(encoding="utf-8"))
        stats = json.loads(stats_path.read_text(encoding="utf-8"))
        chg = json.loads(chg_path.read_text(encoding="utf-8"))

        self.assertGreaterEqual(all_cat["total"], 150)
        self.assertGreaterEqual(bio["total"], 30)
        self.assertEqual(bio["total"], len(bio["programmes"]))
        self.assertEqual(stats["bio_total"], bio["total"])
        self.assertTrue(len(chg["events"]) >= 1)

        # Every tracked record must have required provenance & schema keys
        for p in bio["programmes"]:
            self.assertTrue(p["id"])
            self.assertTrue(p["title"])
            self.assertTrue(p["website"].startswith("http"))
            self.assertTrue(len(p["subdisciplines"]) >= 1)
            self.assertIn("catalogue_synced_utc", p["provenance"])
            self.assertEqual(p["funding"]["eu_monthly_eur"], 1400)

    def test_rss_feed_xml_valid(self) -> None:
        rss_path = ROOT / "feed.xml"
        root = ET.parse(rss_path).getroot()
        self.assertEqual(root.tag, "rss")
        items = root.findall("./channel/item")
        self.assertGreaterEqual(len(items), 1)

    def test_ics_calendar_valid_rfc5545(self) -> None:
        ics = (ROOT / "deadlines.ics").read_text(encoding="utf-8")
        self.assertIn("BEGIN:VCALENDAR", ics)
        self.assertIn("END:VCALENDAR", ics)
        self.assertIn("TRIGGER:-P60D", ics)
        self.assertIn("TRIGGER:-P2D", ics)

    def test_llms_txt_exists(self) -> None:
        txt = (ROOT / "llms.txt").read_text(encoding="utf-8")
        self.assertIn("Erasmus with Hasan", txt)
        self.assertIn("data/biotech_programmes.json", txt)


if __name__ == "__main__":
    unittest.main()
