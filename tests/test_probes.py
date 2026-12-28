"""Offline controls. No account file or private roster is needed."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from seertrace import probes, storage, trials

LOCAL = os.environ.get("SEERTRACE_PROBES_RUN")


def candidate(alias, speed):
    build = {f"pvp_{key}_total": 500 for key in probes.PANEL}
    build.update(
        pvp_speed_total=speed,
        pvp_curHp=500,
        resistance={},
        marks=[],
        effects=[],
        assistMoveId=0,
        skills=[{"id": i, "pp": 30} for i in (1, 2, 3, 20002)] + [{"id": 0, "pp": 0}],
    )
    return {
        "schema": "seertrace.pet/v1",
        "instance": f"{alias}-{speed}",
        "alias": alias,
        "species": 12,
        "level": 100,
        "location": "storage",
        "build": build,
        "source": {"sha256": "a" * 64},
    }


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.a = [candidate("A", i) for i in (296, 297, 298)]
        self.b = [candidate("B", i) for i in (298, 296)]
        self.accounts = [
            {
                "alias": k,
                "title": 0,
                "outfit": [],
                "region": "CN",
                "closed": True,
                "count_matches": True,
                "counts": {"builds": len(rows)},
                "instances": len(rows),
            }
            for k, rows in [("A", self.a), ("B", self.b)]
        ]
        self.rules = SimpleNamespace(
            sources={},
            skill=lambda _: {"max_pp": 30},
            pets={"12": {"skills": [1, 2, 3, 20002], "fifth_skills": []}},
        )

    def test_equal_and_one_point_controls_need_matching_slots(self):
        pairs = list(probes.speed_pairs(self.a, self.b))
        self.assertEqual(
            [(k, l["instance"], r["instance"]) for k, l, r, _ in pairs],
            [
                ("S1", "A-296", "B-296"),
                ("S2", "A-297", "B-296"),
                ("S3", "A-297", "B-298"),
                ("S4", "A-298", "B-298"),
            ],
        )
        kit = self.b[0]["build"]["skills"]
        kit[0], kit[1] = kit[1], kit[0]
        self.assertEqual(list(probes.speed_pairs(self.a, self.b)), [])

    def test_partial_pp_or_extra_modifiers_are_ineligible(self):
        self.a[0]["build"]["skills"][0]["pp"] -= 1
        self.a[1]["build"]["marks"] = [1]
        self.a[2]["build"]["effects"] = [7]
        self.assertFalse(probes._eligible(self.a, self.rules))

    def test_draft_is_not_a_frozen_plan_and_simulator_gets_no_aliases(self):
        plan = probes._draft("S2", self.accounts, (self.a[1], self.b[1]), (20002, 20002), "test")
        with self.assertRaises(ValueError):
            trials.plan(storage.encode(plan).encode())
        rows = probes._eligible(self.a + self.b, self.rules)
        payload = probes._scenario(plan, rows)
        self.assertNotIn("A-297", storage.encode(payload))
        self.assertEqual(len(payload["turns"]), 2)
        plan["sides"]["player"]["team"][0]["build"]["panel"]["spd"] += 1
        with self.assertRaisesRegex(ValueError, "changed build"):
            probes._scenario(plan, rows)

    def test_two_hits_separate_fraction_bases(self):
        self.assertEqual(
            probes.fraction_paths(458, 4),
            {
                "current_floor": [458, 344, 258],
                "current_ceil": [458, 343, 257],
                "maximum_floor": [458, 344, 230],
                "maximum_ceil": [458, 343, 228],
            },
        )
        self.assertEqual(probes.fraction_paths(458, 5)["current_floor"], [458, 367, 294])

    def test_damage_does_not_use_net_change_or_the_opposing_hit(self):
        turn = {
            "uses": [[0, 10001], [1, 10001]],
            "before": [{"slot": 1, "hp": 486}],
            "after": [{"slot": 1, "hp": 286}],
            "events": [{"damage": 50}, {"moveId": 10001, "side": 1}, {"damage": 19, "crit": False}],
        }
        run = {"group": "P0", "suit": None, "seed": 0, "challenger": 1, "turns": [turn]}
        self.assertEqual(next(probes.opening_rows([run]))[6:9], (19, False, 200))
        turn["events"].pop()
        self.assertIsNone(next(probes.opening_rows([run]))[6])
        turn["after"][0]["slot"] = 2
        self.assertIsNone(next(probes.opening_rows([run]))[8])

    def test_handoff_rechecks_sources_and_never_overwrites(self):
        with TemporaryDirectory() as tmp, patch.object(probes, "Rules", return_value=self.rules):
            root = Path(tmp)
            out = root / "out"
            summary = {
                "schema": "seertrace.resources/v1",
                "accounts": self.accounts,
                "references": {},
            }
            probes.write(root / "summary.json", summary)
            probes.write(root / "cases.json", {"A": {"candidates": []}})
            inventory = {}
            for alias, rows in (("A", self.a), ("B", self.b)):
                (root / alias).mkdir()
                raw = "".join(storage.encode(r) + "\n" for r in rows).encode()
                inventory[alias] = storage.digest(raw)
                (root / alias / "pets.jsonl").write_bytes(raw)
            plan = probes._draft("X", self.accounts, (self.a[1], self.b[1]), (20002, 20002), "test")
            for card in plan["sides"].values():
                pet = card["team"][0]
                pet["build"] = {"inventory": pet["build"]}
            probes.write(root / "X.json", plan)
            group = {
                "id": "X",
                "roles": {"player": "A", "enemy": "B"},
                "plan": "X.json",
                "count": 4,
                "concerns": [],
            }
            probes.write(
                root / "queue.json",
                {
                    "schema": "seerjax.private-handoff/v1",
                    "inventory_sha256": inventory,
                    "groups": [group],
                },
            )
            manifest = {
                str(p.relative_to(root)): storage.digest(p.read_bytes())
                for p in root.rglob("*")
                if p.is_file()
            }
            for file in ("sha256.json", "digests.json"):
                probes.write(root / file, manifest)
            result = probes.run(root, root, out)
            self.assertEqual(result["need_positions"], 1)
            self.assertEqual(result["extra_drafts"], 4)
            self.assertFalse((out / "simulation.json").exists())
            with self.assertRaises(FileExistsError):
                probes.run(root, root, out)
            (root / "A/pets.jsonl").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "changed input"):
                probes.run(root, root, root / "changed")


@unittest.skipUnless(LOCAL, "set SEERTRACE_PROBES_RUN for the optional local rehearsal")
class LocalRehearsalTests(unittest.TestCase):
    def test_repeat_run_and_controls(self):
        original = Path(LOCAL).resolve()
        metadata = storage.decode((original / "summary.json").read_bytes())
        workspace = original.parents[2]
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "rehearsal"
            probes.run(
                workspace / "runs/seer-trace" / metadata["audit"],
                workspace / "data/seer-trace" / metadata["handoff"],
                out,
                rehearse=True,
            )

            def files(root):
                return {
                    p.relative_to(root): storage.digest(p.read_bytes())
                    for p in root.rglob("*")
                    if p.is_file()
                }

            self.assertEqual(files(original), files(out))
            data = storage.decode((out / "simulation.json").read_bytes())
            self.assertEqual(data["origin"], "simulation")
            for row in data["runs"]:
                key = row["group"]
                first = row["turns"][0]
                if key in ("P0", "P1", "O1", "S2"):
                    self.assertEqual(first["uses"][0][0], 0)
                if key in ("O0", "S3"):
                    self.assertEqual(first["uses"][0][0], 1)
                if key in ("V0", "V2"):
                    self.assertEqual(first["after"][0]["slot"], 2)
                    self.assertEqual(row["turns"][1]["after"][0]["slot"], 1 if key == "V2" else 2)
