"""All objects in this module are synthetic format tests, never empirical evidence."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from seertrace import calibration, pipeline, storage
from seertrace.__main__ import main

FIXTURE = Path(__file__).resolve().parents[1] / "examples/fixture-notes.json"


def encoded(value):
    return storage.encode(value).encode()


class SourceTests(unittest.TestCase):
    def test_strict_json(self):
        for raw in (b'{"a":1,"a":2}', b'{"k":NaN}', b"1e500", b"-Infinity", b"\xff"):
            with self.assertRaises(ValueError):
                storage.decode(raw)

    def test_history_keeps_duplicates_without_facilitating_identity_leaks(self):
        row = {
            "videoName": "private/path",
            "mode": 0,
            "totalTurn": 1,
            "finishTm": 10,
            "meUid": 123456,
            "foeUid": 234567,
            "winUid": 123456,
            "meBanInfos": [0, 33],
        }
        data = {
            "success": True,
            "code": 200,
            "data": {"recordList": [row, row, row | {"videoName": ""}]},
        }
        records = pipeline.ingest("sequ", {"input": encoded(data)})
        index = records[0]
        self.assertEqual([x["name_occurrences"] for x in index["entries"]], [2, 2, None])
        self.assertEqual(index["entries"][0]["meBanInfos"], [0, 33])
        for term in ("Uid", "private/path", "turns"):
            self.assertNotIn(term, storage.encode(index))
        summary = pipeline.summarize(records)
        self.assertEqual((summary["history_rows"], summary["match_keys"]), (3, 0))
        with self.assertRaises(ValueError):
            calibration.project(index)

    def test_history_empty_is_distinct_from_failure(self):
        value = {"success": True, "code": 200, "data": {"recordList": []}}
        self.assertEqual(pipeline.ingest("sequ", {"input": encoded(value)})[0]["entries"], [])
        for changes in ({"success": False}, {"code": 404}, {"success": 1}):
            with self.assertRaises(ValueError):
                pipeline.ingest("sequ", {"input": encoded(value | changes)})

    def test_capture_keeps_intent_replacement_and_unexecuted_separate(self):
        skill = {"action_type": "skill", "side": "player", "skill_id": 11}
        row = {
            "turn": 2,
            "server_round": 1,
            "first": "enemy",
            "clicked": skill,
            "replacements": [{"side": "player", "action_type": "switch", "to_pet_id": 10}],
            "actions": [skill | {"not_executed": True}, skill | {"side": "enemy", "skill_id": 21}],
            "results": [{"side": "enemy", "hurt": 20, "real_hurt": 0}],
            "state": {
                "player": {
                    "hp": 0,
                    "stages": {"atk": 0},
                    "shown_pp": [{"id": 11, "pp": 0}],
                    "statuses": [],
                    "skills": [{"id": 12, "pp": 4}],
                }
            },
            "predicted": {"player": {"hp": 99}},
        }
        source = {
            "battle_id": 1,
            "rule_mode": "sports",
            "started_at": 11,
            "players": {"player": {"name": "private"}},
            "turns": [row],
            "result": {"winner": "enemy"},
        }
        trace = pipeline.ingest("deepsee", {"input": encoded(source)})[0]
        self.assertNotIn("private", storage.encode(trace))
        self.assertNotIn("predicted", storage.encode(trace))
        self.assertIsNone(trace["context"]["played_at"])
        turn = trace["turns"][0]
        self.assertEqual(turn["server_round"], 1)
        self.assertEqual(
            [e["kind"] for e in turn["events"]],
            [
                "intent",
                "replacement",
                "not_executed",
                "action",
                "first",
                "result",
                "snapshot",
                "end",
            ],
        )
        self.assertEqual(turn["events"][-2]["data"]["pp"], {"11": 0})
        self.assertEqual(
            calibration.project(trace)["turns"],
            [{"turn": 2, "state": {"player": {"hp": 0, "statuses": [], "stages": {"atk": 0}}}}],
        )

    def test_intermediate_capture_not_a_final_battle(self):
        for source in (
            {"battle": {"turns": []}},
            {"battle_id": 1, "turns": []},
            {"battle_id": 1, "turns": [{"turn": 1, "actions": [{"action_type": "pass"}]}]},
        ):
            with self.assertRaises(ValueError):
                pipeline.ingest("deepsee", {"input": encoded(source)})

    def test_archive_rebuild_and_tampering(self):
        with tempfile.TemporaryDirectory() as temp:
            blobs = {"input": FIXTURE.read_bytes(), "evidence": b"fictional attachment"}
            root = Path(temp) / "archive"
            storage.archive(root, blobs)
            storage.archive(root, blobs)
            records = pipeline.ingest("notes", blobs)
            self.assertEqual(pipeline.verify(records, root)["match_keys"], 1)
            with self.assertRaisesRegex(ValueError, "rebuild differs"):
                pipeline.verify([records[0] | {"origin": "unity_replay_view"}], root)
            media = root / storage.digest(blobs["evidence"])
            media.write_bytes(b"unexpected edits")
            with self.assertRaisesRegex(ValueError, "corrupt"):
                pipeline.verify(records, root)
            with self.assertRaisesRegex(ValueError, "corrupt"):
                storage.archive(root, blobs)
            self.assertEqual(media.read_bytes(), b"unexpected edits")
            with self.assertRaisesRegex(ValueError, "invalid source digest"):
                storage.retrieve(root, "../file")

    def test_cli_batch_failure_has_no_partial_output(self):
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "bad"
            path.write_bytes(b"{")
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                status = main(["ingest", "notes", str(FIXTURE), str(path)])
            self.assertEqual(status, 2)
            self.assertEqual(buf.getvalue(), "")

    def test_cli_archive_verify(self):
        with tempfile.TemporaryDirectory() as temp:
            buf = io.StringIO()
            root = Path(temp)
            with contextlib.redirect_stdout(buf):
                self.assertEqual(main(["ingest", "notes", str(FIXTURE), "--archive", temp]), 0)
            path = root / "derived.jsonl"
            path.write_text(buf.getvalue())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(main(["verify", str(path), "--archive", temp]), 0)
            self.assertEqual(storage.decode(buf.getvalue().encode())["views"], {"fixture": 1})
