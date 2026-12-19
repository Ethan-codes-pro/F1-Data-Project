"""Ontology helpers, demo queries, board driver selection, and answer parsing."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from openf1.ask_answer import _accepted, _parse_model_json, load_ontology
from openf1.ask_board import board, role_facts
from openf1.ask_news import _news_limit, news_feed
from openf1.ask_store import _demo_match, reset_caches
from openf1.facts import label_drivers, pick_driver, summarize_weather
from openf1.openrouter import message_text


FIXTURE = ROOT / "tests" / "fixtures" / "ontology_demo"


class FactHelperTests(unittest.TestCase):
    def test_pick_driver_requires_a_known_number(self) -> None:
        drivers = [{"driver_number": 1}, {"driver_number": 4}]
        self.assertEqual(pick_driver(drivers, 4)["driver_number"], 4)
        self.assertEqual(pick_driver(drivers, None)["driver_number"], 1)
        with self.assertRaises(ValueError):
            pick_driver(drivers, 44)

    def test_label_drivers_falls_back_to_the_number(self) -> None:
        rows = label_drivers([{"driver_number": 16}], {})
        self.assertEqual(rows[0]["driver_name"], "#16")

    def test_weather_summary_ignores_zero_temperatures(self) -> None:
        summary = summarize_weather(
            [
                {"air_temperature": 0, "track_temperature": 30, "humidity": 40, "rainfall": 0, "wind_speed": 2},
                {"air_temperature": 22, "track_temperature": 34, "humidity": 50, "rainfall": 1, "wind_speed": 3},
            ]
        )
        self.assertEqual(summary["air_temperature_min"], 22)
        self.assertEqual(summary["track_temperature_max"], 34)
        self.assertTrue(summary["rainfall"])


class DemoStoreTests(unittest.TestCase):
    def test_demo_filters_support_equality_membership_and_ilike(self) -> None:
        self.assertTrue(_demo_match(4, "eq.4"))
        self.assertTrue(_demo_match(4, "in.(1,4)"))
        self.assertTrue(_demo_match("SAFETY CAR", "ilike.*SAFETY*"))
        self.assertFalse(_demo_match("GREEN FLAG", "ilike.*SAFETY*"))

    def test_news_limit_is_clamped(self) -> None:
        self.assertEqual(_news_limit(None), 5)
        self.assertEqual(_news_limit("0"), 1)
        self.assertEqual(_news_limit("99"), 20)
        with self.assertRaises(ValueError):
            _news_limit("many")


class AnswerParseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        load_ontology()

    def test_fenced_json_keeps_only_known_edges(self) -> None:
        parsed = _parse_model_json(
            '```json\n{"answer":"Grid then finish.","entities":["SessionResult","Nope"],'
            '"edges":[{"from":"SessionResult","to":"StartingGrid","verb":"compares_to"},'
            '{"from":"Nope","to":"Nope","verb":"part_of"}]}\n```'
        )
        accepted = _accepted(parsed)
        self.assertEqual(accepted["answer"], "Grid then finish.")
        self.assertEqual(accepted["entities"], ["SessionResult"])
        self.assertEqual(
            accepted["edges"],
            [{"from": "SessionResult", "to": "StartingGrid", "verb": "compares_to"}],
        )

    def test_message_text_falls_back_to_reasoning(self) -> None:
        self.assertEqual(message_text({"content": "", "reasoning": "from reasoning"}), "from reasoning")


class BoardDemoTests(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["DEMO_MODE"] = "1"
        os.environ["DEMO_DIR"] = str(FIXTURE)
        reset_caches()

    def tearDown(self) -> None:
        os.environ.pop("DEMO_MODE", None)
        os.environ.pop("DEMO_DIR", None)
        reset_caches()

    def test_engineer_board_uses_the_requested_driver(self) -> None:
        payload = board("race_engineer", 2024, 10, 4)
        self.assertEqual(payload["driver_number"], 4)
        self.assertEqual(payload["driver"]["full_name"], "Lando Norris")
        self.assertTrue(all(row["driver_number"] == 4 for row in payload["laps"]))

    def test_role_facts_keep_the_selected_driver(self) -> None:
        pack = role_facts("technical_analyst", 10, 4)
        self.assertEqual(pack["driver_number"], 4)
        self.assertEqual(pack["driver"]["full_name"], "Lando Norris")

    def test_demo_news_reads_the_fixture(self) -> None:
        feed = news_feed(5)
        self.assertEqual(feed["stories"][0]["headline"], "Test Grand Prix recap")


if __name__ == "__main__":
    unittest.main()
