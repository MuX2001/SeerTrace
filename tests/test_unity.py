"""Synthetic binary layout tests. All IDs, counters and field values here are invented."""

import struct
import tempfile
import unittest
from pathlib import Path

from seertrace import cache, calibration, collect, pipeline, storage

A, B = 911223344, 944332211
PREFIX = b"test"
INDEX = storage.encode({"day": "2000-01-01", "key": "a" * 64}).encode()


def words(*values):
    return struct.pack(f">{len(values)}I", *values)


def frame(kind, body):
    return words(len(body) + 17) + b"\x01" + words(kind, 0, 0) + body


def team(uid, size=6):
    # Reuse a species across slots. Only the per-side instance key identifies a slot.
    pet = words(101) + bytes(28) + words(50) + bytes(12) + words(600, 600, 60, 70, 80, 90, 100)
    pet += bytes(28) + words(123, 10) + bytes(32)
    return (
        words(uid)
        + b"private".ljust(20, b" ")
        + words(0, size)
        + b"".join(pet + words(x) + bytes(186) for x in range(1, size + 1))
        + bytes(8)
    )


def opening(uid):
    return words(uid, 101) + bytes(16) + words(1, 600, 600, 50) + bytes(159)


def phase(uid, slot):
    return words(uid, slot, 0, 0, 45) + bytes(45) + words(1, 1, 1, 5) + bytes(12)


def attack(uid, slot, tail):
    skill = 123 if uid == A else 0
    body = words(uid, skill, 1, slot, 0, int(bool(skill)), 0, 0, 0, 600, 600, 0, 0)
    body += words(1, 123, 0, 0) + bytes([45]) + bytes(45) + words(0, 1, 1, 1, 5)
    return body + bytes(12 + 4 + 4 + 16 + 4 + 7 + 4 + 20 + 4 + tail)


def draft(small=False):
    values = [9 if small else 1]
    for uid, n in ((B, 6 if small else 12), (A, 10 if small else 12)):
        values += [uid, 1, 0, n]
        for slot in range(1, n + 1):
            values += [101, slot]
        values += [4, 5, 0, 1, 2, 3, 0, 0, 0] if small else [7, 8, 9, 1, 2, 3, 4, 5, 6]
    return struct.pack(f"<{len(values)}I", *values)


def fixture(tail=48, size=6):
    ready = frame(2503, words(2, 0) + team(A, size) + team(B, size))
    start = frame(2504, bytes(8) + opening(A) + opening(B))
    initial = frame(2595, words(0, 1, 2000) + phase(A, 1) + phase(B, 1))
    state = frame(2595, words(1, 1, 1002) + phase(A, 1) + phase(B, 1))
    settle = frame(2505, attack(A, 1, tail) + attack(B, 1, tail))
    closing = frame(2595, words(1, 1, 2001) + phase(A, 1) + phase(B, 1))
    change = frame(2407, words(A, 101, 2) + bytes(16) + words(50, 500, 600, 0) + bytes(163))
    return {
        "index": INDEX,
        "bp": draft(small=size == 3),
        "0": PREFIX + ready + start + initial,
        "1": PREFIX + state + settle,
        "2": PREFIX + closing + change + frame(2596, words(B, 1)),
    }


class UnityTests(unittest.TestCase):
    def test_three_slots_variable_pools_padding_and_boundaries(self):
        blobs = fixture(size=3)
        (trace,) = pipeline.ingest("unity", blobs)
        drafts = [e["data"] for e in trace["turns"][0]["events"] if e["kind"] == "draft"]
        self.assertEqual([len(d["pool"]) for d in drafts], [6, 10])
        for item in drafts:
            self.assertEqual(item["first_two"], [101, 101])
            self.assertEqual(item["selected"], [101, 101, 101])
        bp = blobs["bp"]
        for corrupt in (
            bp[:-4],
            bp + bytes(4),
            bp[:-4] + words(1),
            draft(),
            bp[:16] + bytes(4) + bp[20:],
            bp[:76] + words(1) + bp[80:],
        ):
            with self.assertRaises(ValueError):
                pipeline.ingest("unity", blobs | {"bp": corrupt})
        for size in (2, 4, 5):
            with self.assertRaises(ValueError):
                pipeline.ingest("unity", fixture(size=size))

    def test_layouts_and_privacy(self):
        for size in (44, 48):
            (trace,) = pipeline.ingest("unity", fixture(size))
            self.assertEqual(trace["context"]["attack_tail_bytes"], size)
            self.assertFalse(trace["context"]["fragment"])
            for term in ("private", str(A), str(B)):
                self.assertNotIn(term, storage.encode(trace))
            (turn,) = trace["turns"]
            change, end = turn["events"][-2:]
            self.assertEqual(change["kind"], "change")
            self.assertEqual(change["data"]["slot"], 2)
            self.assertIsNone(end["data"]["winner"])
            self.assertEqual(end["data"]["marker_side"], "enemy")
            self.assertEqual(end["data"]["declared_rounds"], 1)
            (row,) = calibration.project(trace)["turns"]
            self.assertNotIn("actions", row)
            self.assertEqual(row["state"]["player"]["stages"], {"atk": -1})
            (row,) = calibration.project(trace, native_fields=True)["turns"]
            self.assertEqual(len(row["actions"]), 1)
            self.assertEqual(row["actions"][0]["damage"], 0)

    def test_zero_terminal_actor_does_not_declare_a_draw(self):
        blobs = fixture()
        blobs["2"] = PREFIX + frame(2596, words(0, 1))
        (trace,) = pipeline.ingest("unity", blobs)
        end = trace["turns"][-1]["events"][-1]["data"]
        self.assertEqual(
            end, {"winner": None, "marker_actor_raw": 0, "marker_side": None, "declared_rounds": 1}
        )
        self.assertFalse(trace["context"]["fragment"])
        for actor, count in ((0, 2), (123, 1)):
            blobs["2"] = PREFIX + frame(2596, words(actor, count))
            with self.assertRaisesRegex(ValueError, "unexpected terminal marker"):
                pipeline.ingest("unity", blobs)

    def test_prefix_is_partial(self):
        blobs = fixture()
        del blobs["2"], blobs["bp"]
        (trace,) = pipeline.ingest("unity", blobs)
        self.assertTrue(trace["context"]["fragment"])
        self.assertNotIn("end", [x["kind"] for x in trace["turns"][0]["events"]])

    def test_reject_corrupt_unknown_or_inconsistent(self):
        raw = fixture()
        for corrupt in (
            {"0": raw["0"][:-1]},
            {"0": b"lost" + raw["0"][4:]},
            {"1": PREFIX + frame(100, b"") + raw["1"][4:]},
            {"1": raw["1"] + b"x"},
            {"2": PREFIX + frame(2596, words(A, 3))},
            {"bp": raw["bp"][:-4] + bytes(4)},
            {"4": raw["2"]},
            {"1": raw["1"].replace(words(A, 123, 1, 1), words(A, 123, 1, 3))},
            {"1": raw["1"].replace(words(1, 1, 1, 5), words(1, 1, 1, 6), 1)},
            {"1": raw["1"].replace(words(A, 123, 1, 1), words(A, 123, 2, 1))},
            {"1": fixture(40)["1"]},
            {"1": PREFIX + words(0xFFFFFFFF) + b"\x01" + bytes(12)},
        ):
            with self.assertRaises(ValueError):
                pipeline.ingest("unity", raw | corrupt)
            self.assertEqual(pipeline.describe(raw | corrupt)["status"], "unparsed")

    def test_private_index_roundtrip(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            day = root / "record/2000_01_01"
            day.mkdir(parents=True)
            for role, value in fixture().items():
                if role != "index":
                    (day / f"{A}_{B}_1000000000_{role}.replay").write_bytes(value)
            (source,) = cache.groups(root / "record")
            archive = root / "objects"
            storage.archive(archive, source)
            index = pipeline.describe(source)
            self.assertEqual(index["status"], "with_marker")
            self.assertNotIn(str(A), storage.encode(index))
            records = pipeline.from_index([index], archive)
            self.assertEqual(pipeline.verify(records, archive)["turn_rows"], 1)

    def test_collect_mixed_and_compare(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            day = root / "record/2000_01_01"
            day.mkdir(parents=True)
            blobs = fixture()
            for part in ("0", "1", "bp"):
                (day / f"100_200_300_{part}.replay").write_bytes(blobs[part])
            stray = day / "400_500_600_0.replay"
            stray.write_bytes(b"incomplete")
            initial = collect.collect(day, root)
            self.assertEqual(initial["groups_found"], 2)
            self.assertEqual(initial["unity"]["partial"], 1)
            self.assertEqual(len(initial["unparsed"]), 1)
            archive = root / "data/seer-trace/objects"
            self.assertEqual(
                storage.retrieve(archive, storage.digest(b"incomplete")), b"incomplete"
            )
            old = Path(initial["output"])
            (day / "100_200_300_2.replay").write_bytes(blobs["2"])
            stray.write_bytes(blobs["0"])
            progress = collect.collect(day, root, old)
            self.assertEqual(progress["unity"]["with_marker"], 1)
            change = progress["changes"]
            self.assertEqual(change["previous_index_sha256"], initial["index_sha256"])
            self.assertEqual(change["groups_added"], 0)
            self.assertEqual(change["net_files"], 1)
            self.assertEqual(change["files_unchanged"], 3)
            self.assertEqual(change["files_modified"], 1)
            updates = [(g["before"], g["after"]) for g in change["groups"]]
            self.assertIn(("partial", "with_marker"), updates)
            index = Path(progress["output"]) / "cache-index.jsonl"
            rows = [r for _, r in storage.lines(index.read_bytes())]
            self.assertEqual(cache.changes(index, rows)["groups"], [])
            self.assertEqual(cache.changes(index, rows[:1])["groups_removed"], 1)
            with self.assertRaisesRegex(ValueError, "duplicate group"):
                cache.changes(index, rows * 2)
