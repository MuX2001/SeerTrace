"""Optional read-only tests on actual supplied transcripts and local private archives."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from seertrace import calibration, model, pipeline, storage

ROOT = Path(__file__).resolve().parents[1]
REPLAYS = ROOT / "refs/AstraSeer-main/replays"
READER = ROOT.parent / "seer-jax/seerjax/replay.py"
LOCAL = os.environ.get("SEERTRACE_UNITY_RUN")


def roundtrip(test, record):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "view.json"
        path.write_text(storage.encode(record), encoding="utf-8")
        output = subprocess.check_output([sys.executable, "-B", str(READER), str(path)])
        test.assertEqual(json.loads(output), {k: v for k, v in record.items() if k != "seertrace"})


class CalculationTests(unittest.TestCase):
    def test_interval_inversion_against_enumeration(self):
        # Independently enumerate every possible HP for two rounding conventions.
        for cap in (1, 16, 79, 999, 1099, 1100, 2000, 3000):
            for nearest in (False, True):
                expected = [[] for _ in range(1001)]
                for hp in range(cap + 1):
                    scaled, remainder = divmod(hp * 1000, cap)
                    expected[scaled + int(nearest and remainder * 2 >= cap)].append(hp)
                for pct, values in enumerate(expected):
                    lo, hi = calibration._window(cap, pct, nearest)
                    self.assertEqual(list(range(lo, hi + 1)), values)


@unittest.skipUnless(REPLAYS.is_dir(), "requires the supplied AstraSeer transcription files")
class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.blobs = {
            "opening": (REPLAYS / "field/alpha_opening.json").read_bytes(),
            "continuation": (REPLAYS / "逐回合实战.json").read_bytes(),
        }
        (self.trace,) = pipeline.ingest("astra-field", self.blobs)

    def test_observation_windows(self):
        self.assertEqual(len(self.trace["turns"]), 8)
        records = calibration.project(self.trace)
        self.assertEqual(sum(len(r["actions"]) for r in records["turns"]), 16)
        fourth = records["turns"][3]
        self.assertEqual(
            fourth["actions"][0],
            {
                "action_type": "skill",
                "side": "enemy",
                "skill_id": 36141,
                "damage": 204,
                "target_hp": 653,
            },
        )
        self.assertEqual(fourth["hp"]["player"]["hp"], 957)
        self.assertEqual(records["turns"][7]["actions"][0]["damage"], 0)
        self.assertNotIn("damage", records["turns"][0]["actions"][0])
        self.assertTrue(all("enemy" not in t["hp"] for t in records["turns"]))
        sixth = self.trace["turns"][5]["events"]
        self.assertEqual(sixth[-2]["data"]["pp"]["29466"], 0)
        self.assertEqual(
            [e["data"]["levels"] for e in sixth if e["kind"] == "stage_icons"], [[1] * 6, [0] * 6]
        )

    def test_hp_hypotheses(self):
        result = calibration.field_hp(self.trace, 3000)
        self.assertEqual(result["methods"]["nearest_half_up"]["joint"], [1099, 1100])
        self.assertEqual(result["methods"]["floor"]["joint"], [])

    def test_disagreeing_window_is_rejected(self):
        tail = storage.decode(self.blobs["continuation"])
        tail[0]["before"]["active"] += 1
        with self.assertRaisesRegex(ValueError, "selection window"):
            pipeline.ingest(
                "astra-field", self.blobs | {"continuation": storage.encode(tail).encode()}
            )

    def test_uncertain_batch(self):
        records = []
        for path in (REPLAYS / "turns.jsonl", REPLAYS / "holdout/turns.jsonl"):
            records += pipeline.ingest("astra-previews", {"turns": path.read_bytes()})
        summary = pipeline.summarize(records)
        self.assertEqual(summary["match_splits"], {"fit": 65, "holdout": 26, "external": 19})
        self.assertEqual(summary["turn_rows"], 3519)
        self.assertEqual(summary["coverage"]["gap"], 62)
        self.assertEqual(summary["events"]["candidate/banner"], 271)
        self.assertNotIn("reported/action", summary["events"])
        with self.assertRaisesRegex(ValueError, "no comparable"):
            calibration.project(records[0])

    @unittest.skipUnless(READER.exists(), "requires optional sibling reader")
    def test_projection_reader(self):
        roundtrip(self, calibration.project(self.trace))


@unittest.skipUnless(LOCAL, "set SEERTRACE_UNITY_RUN for the optional private archive check")
class LocalTests(unittest.TestCase):
    def test_unity_and_downstream(self):
        folder = Path(LOCAL)
        archive = Path(
            os.environ.get("SEERTRACE_ARCHIVE", Path.home() / "workspace/data/seer-trace/objects")
        )
        traces = [t for _, t in storage.lines((folder / "trajectories.jsonl").read_bytes())]
        summary = pipeline.verify(traces, archive)
        previous = storage.decode((folder / "summary.json").read_bytes())
        self.assertEqual(summary, {k: previous[k] for k in summary})
        self.assertEqual(summary["turn_rows"] * 2, summary["events"]["reported/attack_block"])
        for trace in traces:
            model.validate(trace)
            self.assertEqual(trace["origin"], "unity_replay")
            self.assertEqual(
                len(trace["turns"]),
                sum(
                    e["kind"] == "snapshot" and e["data"]["phase"] == "settlement"
                    for t in trace["turns"]
                    for e in t["events"]
                )
                // 2,
            )
            for opt in (False, True):
                record = calibration.project(trace, native_fields=opt)
                self.assertEqual(len(trace["turns"]), len(record["turns"]))
                if READER.exists():
                    roundtrip(self, record)
