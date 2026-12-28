"""Invented operator reports exercise the workflow without running games."""

import copy
import unittest
from pathlib import Path

from seertrace import calibration, order, pipeline, storage, trials

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
PLAN = (EXAMPLES / "private-plan.json").read_bytes()


def notes():
    return storage.decode((EXAMPLES / "fixture-notes.json").read_bytes())


def ingest(record, **extra):
    return pipeline.ingest("notes", {"input": storage.encode(record).encode(), **extra})[0]


def view(n, side, reverse=False, host=None, creator=None):
    settings = trials.plan(PLAN)
    actions = [
        {
            "kind": "action",
            "basis": "reported",
            "side": s,
            "data": settings["sides"][s]["script"][0]["choice"],
        }
        for s in ("player", "enemy")
    ]
    intent = actions[int(side == "enemy")] | {"kind": "intent"}
    record = notes()
    del record["match_id"]
    record.update({k: settings[k] for k in ("region", "mode", "client_version")})
    record.update(trial=n, private_agreed=True, perspective=side, origin="private_live", host=host)
    record["room_creator"] = creator
    record["turns"][0]["events"] = [intent, *(actions[::-1] if reverse else actions)]
    return ingest(record, plan=PLAN)


class TrialTests(unittest.TestCase):
    def test_cards_are_separate_and_reproducible(self):
        a, b = (list(trials.schedule(PLAN, s)) for s in ("player", "enemy"))
        self.assertEqual(a, list(trials.schedule(PLAN, "player")))
        self.assertEqual([t["match_id"] for t in a], [t["match_id"] for t in b])
        self.assertEqual([t["room_creator"] for t in a], ["player", "enemy"] * 2)
        self.assertNotEqual(a[0]["script"], b[0]["script"])
        self.assertNotIn("sides", a[0])
        self.assertNotEqual(
            next(trials.schedule(PLAN + b" ", "player"))["match_id"], a[0]["match_id"]
        )

    def test_two_views_one_exposure(self):
        records = [
            view(1, "player"),
            view(1, "enemy"),
            view(2, "player", True),
            view(2, "enemy", True),
            view(3, "player", True),
            view(3, "enemy"),
        ]
        self.assertEqual(pipeline.summarize(records)["match_keys"], 3)
        report = order.study(PLAN, records, 1)
        self.assertEqual(report["exclusions"], {"3": "view_disagreement", "4": "missing_view"})
        group = report["by_reported_host"]["unknown"]
        self.assertEqual(group["fraction"], 0.5)
        self.assertEqual(group["eligible"], 2)
        self.assertAlmostEqual(group["wilson95"][0], 0.09453, places=4)
        self.assertIsNone(report["by_reported_host"]["player"]["fraction"])

    def test_exclude_disagreement_and_missed_decisions(self):
        records = [
            view(1, "player", host="enemy"),
            view(1, "enemy", host="player"),
            view(2, "player"),
            view(2, "enemy"),
            view(3, "player"),
            view(3, "enemy"),
        ]
        records[2]["turns"][0]["events"][0]["data"]["skill_id"] = 100
        records[4]["turns"][0]["events"][0]["basis"] = "candidate"
        self.assertEqual(
            order.study(PLAN, records, 1)["exclusions"],
            {
                "1": "host_conflict",
                "2": "off_script",
                "3": "unconfirmed_intent",
                "4": "missing_view",
            },
        )

    def test_room_creator_does_not_determine_host(self):
        records = [
            view(1, "player", host="enemy", creator="player"),
            view(1, "enemy", host="enemy", creator="player"),
            view(2, "player", host="player"),
            view(2, "enemy"),
            view(3, "player", creator="enemy"),
            view(3, "enemy", creator="player"),
        ]
        result = order.study(PLAN, records, 1)
        self.assertEqual(
            result["paired"]["1"], {"first": "player", "host": "enemy", "room_creator": "player"}
        )
        self.assertEqual(
            result["paired"]["2"], {"first": "player", "host": None, "room_creator": None}
        )
        self.assertEqual(result["by_reported_host"]["player"]["eligible"], 1)
        self.assertEqual(result["exclusions"]["3"], "room_creator_conflict")
        with self.assertRaisesRegex(ValueError, "room_creator"):
            view(1, "player", creator="both")

    def test_private_auth_and_plan(self):
        record = notes() | {"origin": "private_live"}
        with self.assertRaises(ValueError):
            ingest(record)
        with self.assertRaises(ValueError):
            ingest(record, plan=PLAN)
        with self.assertRaisesRegex(ValueError, "plan mismatch"):
            ingest(record | {"private_agreed": True, "trial": 1}, plan=PLAN)
        with self.assertRaises(ValueError):
            order.study(PLAN, [ingest(notes())], 1)

    def test_projection_keeps_known_zeros_and_rejects_artificial_sources(self):
        for origin in ("fixture", "simulation"):
            with self.assertRaises(ValueError):
                calibration.project(ingest(notes() | {"origin": origin}))
        source = notes() | {"origin": "unity_replay_view"}
        trace = ingest(source)
        row = calibration.project(trace)["turns"][0]
        self.assertEqual(
            row["actions"],
            [{"action_type": "skill", "side": "player", "skill_id": 11, "damage": 0}],
        )
        self.assertEqual(row["state"]["enemy"], {"hp": 440, "stages": {"atk": 0}, "statuses": []})
        with self.assertRaises(ValueError):
            calibration.project(trace, native_fields=True)
        source["turns"][0]["order"] = "unknown"
        self.assertNotIn("actions", calibration.project(ingest(source))["turns"][0])

    def test_multiple_hits_do_not_become_an_invented_total(self):
        source = notes() | {"origin": "unity_replay_view"}
        events = source["turns"][0]["events"]
        events.insert(4, copy.deepcopy(events[3]))
        projected = calibration.project(ingest(source))
        self.assertNotIn("damage", projected["turns"][0]["actions"][0])
        self.assertEqual(projected["seertrace"]["skipped"]["multiple_hits"], 2)

    def test_invalid_values_and_mislinks(self):
        for index, field, value in [
            (0, "hp", True),
            (0, "pp", {"11": -1}),
            (2, "skill_id", 0),
            (3, "action_index", 1),
            (4, "statuses", [{}]),
            (4, "stages", {"atk": 7}),
        ]:
            source = notes()
            source["turns"][0]["events"][index]["data"][field] = value
            with self.assertRaises(ValueError):
                ingest(source)
        for update in ({"side": "player"}, {"basis": "certain"}, {"kind": "unsupported"}):
            source = notes()
            source["turns"][0]["events"][3].update(update)
            with self.assertRaises(ValueError):
                ingest(source)

    def test_distinct_replacement_and_terminal(self):
        source = notes()
        events = source["turns"][0]["events"]
        events.append(
            {
                "kind": "replacement",
                "side": "enemy",
                "basis": "reported",
                "data": {"action_type": "switch", "to_pet_id": 222, "slot": 3},
            }
        )
        events.append({"kind": "end", "side": None, "basis": "reported", "data": {"winner": None}})
        self.assertEqual(len(ingest(source)["turns"]), 1)
        events.append(events[0])
        with self.assertRaisesRegex(ValueError, "after battle end"):
            ingest(source)

    def test_whole_match_splits_and_order(self):
        one = ingest(notes())
        with self.assertRaisesRegex(ValueError, "crosses splits"):
            pipeline.summarize([one, one | {"split": "holdout"}])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            pipeline.summarize([one, one])
        source = notes()
        source["turns"] *= 2
        with self.assertRaisesRegex(ValueError, "decreasing"):
            ingest(source)
