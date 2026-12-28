"""Independent standard-library checks on the copy delivered to SeerJAX."""

import csv
import hashlib
import json
import os
import unittest
from collections import Counter
from pathlib import Path


@unittest.skipUnless(os.environ.get("SEERTRACE_DELIVERY"), "requires the local SeerJAX handoff")
class Delivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SEERTRACE_DELIVERY"])
        cls.manifest = json.loads((root / "manifest.json").read_bytes())
        for name, sha in cls.manifest["sha256"].items():
            if (
                Path(name).name != name
                or hashlib.sha256((root / name).read_bytes()).hexdigest() != sha
            ):
                raise ValueError("changed handoff file")
        cls.report = json.loads((root / "summary.json").read_bytes())
        cls.turns = {}
        with (root / "turns.jsonl").open(encoding="utf8") as f:
            for line in f:
                r = json.loads(line)
                key = (r["group"], r["trial"], r["turn"])
                if key in cls.turns:
                    raise ValueError("duplicate settlement")
                cls.turns[key] = r
        with (root / "observations.csv").open(encoding="utf-8-sig", newline="") as f:
            cls.observations = list(csv.DictReader(f))
        with (root / "trials.csv").open(encoding="utf-8-sig", newline="") as f:
            cls.trials = list(csv.DictReader(f))

    def block(self, g, n, t, side="player"):
        row = self.turns[g, n, t]
        self.assertTrue(row["window"])
        (value,) = [b for b in row["blocks"] if b["side"] == side]
        return value

    def test_receipt(self):
        cases = self.report["sources"]
        self.assertEqual(len({r["replay"]["match_id"] for r in cases}), 118)
        self.assertEqual(len(self.turns), 991)
        self.assertEqual(len(self.trials), 126)
        self.assertEqual(
            sum(r["scheduled"] == "True" and r["status"] == "verified" for r in self.trials), 92
        )
        self.assertEqual(
            {r["group"] for r in self.trials if r["status"] == "skipped"}, {"K1", "K5"}
        )
        self.assertEqual(
            Counter(r["覆盖"] for r in self.observations),
            {"双端及回放": 282, "已提前击倒": 70, "按条件跳过": 16},
        )
        for r in self.observations:
            self.assertFalse(r["自己实际点击"] or r["点击前合法按钮"])
            if r["覆盖"] != "双端及回放":
                self.assertFalse(r["结算技能编号"] or r["双方提交中的本方操作"])
        for r in cases:
            self.assertGreaterEqual(r["min_spacing_ns"], 500_000_000)
            self.assertEqual(r["turns"], r["replay"]["rounds"])
            for n in range(1, r["turns"] + 1):
                self.assertIn((r["group"], r["trial"], n), self.turns)

    def test_order_and_pp(self):
        zero = []
        for g, move, pp in (("J0", 28906, 5), ("J1", 37683, 20)):
            for n in range(1, 5):
                for t, first in ((1, "enemy"), (2, "player")):
                    r = self.turns[g, n, t]
                    self.assertEqual(r["blocks"][0]["side"], first)
                    self.assertEqual(r["submitted"], {"player": move, "enemy": 36235})
                    b = self.block(g, n, t)
                    self.assertEqual(b["pp"][str(move)], pp - t)
                    self.assertGreater(b["hp"] * 2, b["max_hp"])
                    if self.block(g, n, t, "enemy")["atk_times"] == 0:
                        zero.append((g, n, t))
        self.assertEqual(zero, [("J1", 1, 2), ("J1", 3, 2)])

    def test_dual_wind_and_segments(self):
        for n in range(1, 5):
            self.assertGreater(self.block("D0", n, 1)["hurt"], 0)
            self.assertEqual(self.block("D1", n, 2)["hurt"], 0)
            p = next(p for p in self.turns["D3", n, 2]["phases"] if p["code"] == 102)
            self.assertEqual([s["id"] for s in p["enemy"]["statuses"]], [7])
            for g, t in (("W0", 1), ("W1", 2)):
                b = self.block(g, n, t)
                self.assertEqual(b["skill_id"], 38570)
                self.assertEqual(b["max_hp"], 1045 + 599 * 60 // 100)
            self.assertEqual(self.block("W1", n, 1)["max_hp"], 1045)
            self.assertEqual(self.block("J2", n, 1)["atk_times"], 1)
        self.assertEqual(self.block("W0", 2, 1)["atk_times"], 0)
        self.assertEqual(self.block("W0", 2, 2)["max_hp"], 1045 + 599 * 80 // 100)

    def test_forms(self):
        for n in range(1, 5):
            for g, level, abnormal in (("X0", 3, 21), ("X1", 2, 7)):
                signs = []
                for t in range(1, 6):
                    b = self.block(g, n, t)
                    self.assertEqual(b["skill_id"], 29269)
                    self.assertEqual(b["hp"], 1076)
                    signs.extend((i["id"], i["lv"]) for i in b["signs"])
                self.assertEqual(signs, [(150, 3), (150, 2), (150, 1), (151, level), (151, level)])
                self.assertIn(abnormal, [s["id"] for s in self.block(g, n, 5, "enemy")["statuses"]])
