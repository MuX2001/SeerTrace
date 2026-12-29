"""Small deterministic checks for the intervention, substitutions and HP ledger."""

import io
import json
import os
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from seertrace import (
    chenxi,
    duel_batch,
    duel_batch_review,
    duel_delivery,
    duel_events,
    duel_evidence,
    duel_setup,
    duel_speed,
    duel_team,
)


class StudyProfileTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "duel-profile.json"
        self.enterContext(patch.object(duel_batch, "PROFILE", self.path))
        duel_batch.profile.cache_clear()
        self.addCleanup(duel_batch.profile.cache_clear)
        self.data = {
            "manifest": "a" * 64,
            "durable": {"ALPHA": "ALPHA-0001", "BETA": "BETA-0002"},
        }

    def test_profile_is_private_and_required_only_for_the_pinned_study(self):
        with self.assertRaisesRegex(ValueError, "duel-profile"):
            duel_batch.profile()
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        self.path.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "duel-profile"):
            duel_batch.profile()
        self.path.chmod(0o600)
        self.assertEqual(duel_batch.profile(), self.data)

    def test_invalid_profile_never_echoes_values(self):
        for key, value in [
            ("manifest", "private-value"),
            ("manifest", 123),
            ("durable", {"ALPHA": "BETA-0001", "BETA": "BETA-0002"}),
            ("durable", {}),
        ]:
            self.path.write_text(json.dumps(self.data | {key: value}), encoding="utf-8")
            self.path.chmod(0o600)
            with self.assertRaisesRegex(ValueError, "duel-profile") as caught:
                duel_batch.profile()
            self.assertNotIn("private-value", str(caught.exception))

    def test_unapproved_handoff_fails_before_inventory_or_output(self):
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        self.path.chmod(0o600)
        (self.root / "sha256.json").write_bytes(b"{}")
        (self.root / "schedule.json").write_text(json.dumps({"manifest": "b" * 64}))
        with self.assertRaisesRegex(ValueError, "unknown handoff"):
            duel_batch.prepare(self.root, self.root, [])
        with self.assertRaisesRegex(ValueError, "unexpected batch"):
            list(duel_batch_review.collect(self.root))
        with self.assertRaisesRegex(ValueError, "unrecognized handoff"):
            duel_delivery.make(self.root, self.root, self.root / "out")
        self.assertFalse((self.root / "out").exists())


def block(side, skill, hurt=0, times=1):
    return {
        "side": side,
        "skill_id": skill,
        "hurt": hurt,
        "atk_times": times,
        "real_hurt": 0,
        "gain_raw": 0,
    }


class ChenxiTests(unittest.TestCase):
    def test_zero_hit_number_and_missing_damage(self):
        args = (
            {"player": 346, "enemy": 418},
            {"player": 486, "enemy": 528},
            [block("player", 10001, 0, 0), block("enemy", 10001, 20)],
            {"player": [2512, 2520], "enemy": [2512, 2520, 2530]},
        )
        self.assertEqual(chenxi.settle(*args)["enemy"]["prediction"], 363)
        self.assertEqual(chenxi.settle(*args)["player"]["prediction"], 256)
        self.assertEqual(chenxi.settle(*args, variant="hits_only")["enemy"]["prediction"], 463)
        self.assertEqual(
            chenxi.settle(*args, variant="zero_fixed_only")["enemy"]["prediction"], 263
        )

    def test_control(self):
        cap = {"player": 486, "enemy": 528}
        for n, hp in enumerate((286, 301, 316)):
            reserve = {"player": [2512, 2520][:n], "enemy": [2512, 2520, 2530]}
            for count, red in ((0, 0), (1, 23)):
                rows = chenxi.settle(
                    cap, cap, [block("player", 20001), block("enemy", 10001, red, count)], reserve
                )
                self.assertEqual(rows["player"]["prediction"], hp)
                self.assertEqual(rows["enemy"]["prediction"], 528)
        self.assertEqual(chenxi.peach([2512, 2512, 2520, 2530, 3512]), 45)

    def test_threshold_and_action_order(self):
        rows = [block("enemy", 10009, 117), block("player", 10009, 103)]
        args = (
            {"player": 312, "enemy": 360},
            {"player": 482, "enemy": 515},
            rows,
            {"player": [2512, 2520], "enemy": [2512, 2520, 2530]},
        )
        result = chenxi.settle(*args)
        self.assertEqual(result["enemy"]["post_red"], 257)
        self.assertEqual(result["enemy"]["prediction"], 302)
        self.assertEqual(chenxi.settle(*args, variant="exact_half")["enemy"]["prediction"], 402)
        self.assertEqual(result["player"]["prediction"], 225)
        self.assertEqual(result["enemy"]["fixed"], 100)

    def test_no_revival_or_status_damage(self):
        hp = {"player": 50, "enemy": 450}
        caps = {"player": 486, "enemy": 528}
        rows = chenxi.settle(
            hp,
            caps,
            [block("enemy", 10003, 55), block("player", 0, 0, 0)],
            {"player": [2512], "enemy": [2520]},
        )
        self.assertEqual(rows["player"]["prediction"], 0)
        self.assertEqual(rows["enemy"]["prediction"], 465)


class DriverTests(unittest.IsolatedAsyncioTestCase):
    def test_missing_and_truncated_slots_are_unobserved(self):
        template = "组别,局号,计划建房,回合,记录侧\nK1,1,A,1,A\nW0,1,A,2,B\n".encode()
        s = {
            "host": "player",
            "client": "test",
            "seated_at": "date",
            "run": "r",
            "match": "1",
            "replay": {"match_id": "ref"},
        }
        skipped, short = duel_delivery.observations(template, {("W0", 1): s}, {})
        self.assertEqual(skipped["覆盖"], "按条件跳过")
        self.assertEqual(short["覆盖"], "已提前击倒")
        self.assertEqual(short["结算技能编号"], "")
        with self.assertRaises(ValueError):
            duel_delivery.observations(template, {}, {})

    def test_no_semantic_aliasing_of_status_ids(self):
        mapping = {k: (name, sid) for k, name, sid in duel_delivery.STATUSES}
        self.assertEqual(mapping[6], ("害怕", 7))
        self.assertEqual(mapping[7], ("疲惫", 6))
        self.assertIsNone(mapping[21][1])

    def test_forms_limit_to_known_skills_and_original_fifth(self):
        worn = [38274, 29270, 29269, 38273, 38275]
        p = {"id": 4872, "skills": [{"id": i, "pp": 9} for i in worn]}
        for skill in (29267, 29268):
            v = duel_setup.Setup.form_slots(p, [skill, 29269, 29270, 38274, 38275])
            self.assertEqual(v["skills"][0], {"id": skill, "pp": 1})
        self.assertEqual(duel_setup.Setup.form_slots(p, worn), p)
        for ids in ([10001, *worn[1:]], [*worn[:3], 29267, 29268], [29267, 29268, *worn[2:]]):
            with self.assertRaises(ValueError):
                duel_setup.Setup.form_slots(p, ids)

    def test_batch_slots_are_unique(self):
        all_slots = sum(duel_batch.BLOCKS.values(), ())
        self.assertEqual(len(set(all_slots)), len(all_slots))
        self.assertFalse(any(g in {"K1", "K5"} for g, _ in all_slots))
        for block in duel_batch.BLOCKS.values():
            self.assertEqual(len({g in duel_batch.REVERSED for g, _ in block}), 1)

    def test_only_explicit_hp_controls_and_z0_have_reserves(self):
        three = (2512, 2530, 2520)
        expected = {
            "H0": ((), three),
            "H1": ((2512,), three),
            "H2": ((2512, 2520), three),
            "H4": ((), three),
            "Z0": ((2512, 2520), three),
        }
        for group, _ in sum(duel_batch.BLOCKS.values(), ()):
            a, b = expected.get(group, ((), ()))
            self.assertEqual(duel_batch.reserve_ids(group), {"player": a, "enemy": b}, group)

    def test_reserves_must_resolve_to_unique_audited_individuals(self):
        backup = [{"id": 2512, "catchTime": i} for i in (7, 8)]
        for ids in ((2520,), (2512,), (2512, 2512)):
            with self.assertRaises(ValueError):
                duel_team.resolve_reserve(backup, ids)

    def test_only_legacy_runs_can_inherit_backup_when_reading_evidence(self):
        with TemporaryDirectory() as tmp, patch.object(duel_team.resources, "bags") as bags:
            root = Path(tmp)
            for alias in ("ALPHA", "BETA"):
                (root / f"{alias}.original.bag").write_bytes(b"fixture")
            bags.return_value = {"reserve": [{"id": 2512}, {"id": 3519}]}
            plan = root / "O0.json"
            plan.write_text('{"client_version":"seertrace.calibration/v1"}')
            folder = root / "01-O0-1"
            self.assertEqual(duel_evidence.reserve(folder)["player"], [2512, 3519])
            plan.write_text(json.dumps({"client_version": duel_batch.VERSION}))
            with self.assertRaisesRegex(ValueError, "missing pre-match"):
                duel_evidence.reserve(folder)
            (root / "H1.json").write_bytes(plan.read_bytes())
            actual = {"player": [2512], "enemy": [2512, 2530, 2520]}
            record = root / "02.reserve.json"
            record.write_text(json.dumps(actual))
            self.assertEqual(duel_evidence.reserve(root / "02-H1-1"), actual)
            for wrong in ([2520], [2512, 3519], []):
                record.write_text(json.dumps(actual | {"player": wrong}))
                with self.assertRaisesRegex(ValueError, "wrong pre-match"):
                    duel_evidence.reserve(root / "02-H1-1")

    async def test_voluntary_switch_consumes_choice(self):
        s = SimpleNamespace(
            problem=None, _send=lambda *args: None, _writer=SimpleNamespace(drain=AsyncMock())
        )
        view = duel_events.View(s, "player", io.StringIO())
        view.receive(2503, 0, b"roster")
        await view.submit(2407, 123, turn=1, slot=2)
        with self.assertRaises(ValueError):
            await view.submit(2405, 10001, turn=1)
        await view.submit(2405, 10001, turn=2)
        self.assertEqual(view.submitted, [{"slot": 2}, 10001])

    async def test_item_guard(self):
        s = SimpleNamespace(
            problem=None, _send=lambda *args: None, _writer=SimpleNamespace(drain=AsyncMock())
        )
        v = duel_events.View(s, "player", io.StringIO())
        v.receive(2503, 0, b"roster")
        await v.submit(2405, 10001, turn=1)
        with self.assertRaises(ValueError):
            await v.submit(2406, 123, 300078, 0, turn=2)
        await v.submit(2406, 123, 300079, 0, turn=2)
        with self.assertRaises(ValueError):
            await v.submit(2406, 123, 300079, 0, turn=2)

    async def test_reserve_recovery_after_interruption(self):
        def pet(pid):
            return {"id": pid, "catchTime": pid + 1000, "skills": []}

        team = duel_team.Team("LOCAL", [pet(12), pet(32)], {}, {})
        original = {
            "active": [pet(1), pet(2)],
            "reserve": [pet(i) for i in (3519, 2520, 3512, 2512)],
        }
        current = {"active": team.target, "reserve": original["reserve"].copy()}

        async def update(cmd, key, pos):
            self.assertEqual(cmd, 2304)
            target = pet(key - 1000)
            if pos == 3:
                current["reserve"].remove(target)
            else:
                self.assertEqual(pos, 2)
                current["reserve"].append(target)

        with (
            TemporaryDirectory() as root,
            patch.object(duel_team, "read", new=AsyncMock(return_value=current)),
            patch.object(
                duel_setup.resources,
                "bags",
                side_effect=lambda obj: {k: list(v) for k, v in obj.items()},
            ),
        ):
            mgr = duel_setup.Setup(None, team, original, Path(root), {})
            mgr.move = update
            for group in ("H1", "H0", "H2", "O0", "Z0"):
                ids = duel_batch.reserve_ids(group)["player"]
                await mgr.select(replace(team, reserve=ids))
                self.assertEqual(current["reserve"], [pet(i) for i in ids])
            current["reserve"].pop()
            recovery = duel_setup.Setup(None, team, original, Path(root), {})
            recovery.move = update
            await recovery.set_reserve(restore=True)
            self.assertEqual(current["reserve"], original["reserve"])
            current["reserve"].append(pet(999))
            with self.assertRaisesRegex(ValueError, "unexpected reserve"):
                await recovery.set_reserve()

    async def test_pre_match_record_rejects_any_unplanned_pet(self):
        team = duel_team.Team("LOCAL", [{"id": 12}, {"id": 32}], {}, {})
        teams = dict.fromkeys(("player", "enemy"), team)
        bag = {"active": team.target, "reserve": []}
        managers = {s: SimpleNamespace(current=AsyncMock(return_value=bag)) for s in teams}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "01-P0-1"
            (root / "P0.json").write_text(json.dumps({"client_version": duel_team.PILOT_VERSION}))
            with self.assertRaisesRegex(ValueError, "missing pre-match"):
                duel_evidence.reserve(folder)
            await duel_team.record_reserve(root, 1, managers, teams)
            self.assertEqual(duel_evidence.reserve(folder), {"player": [], "enemy": []})
            for slot in ("active", "reserve"):
                managers["enemy"].current.return_value = bag | {slot: [*bag[slot], {"id": 3519}]}
                with self.assertRaisesRegex(ValueError, "before pairing"):
                    await duel_team.record_reserve(root, 2, managers, teams)
                self.assertFalse((root / "02.reserve.json").exists())
            (root / "01.reserve.json").write_text('{"player":[2512],"enemy":[]}')
            with self.assertRaisesRegex(ValueError, "wrong pre-match"):
                duel_evidence.reserve(folder)

    async def test_speed_requires_a_real_panel_change_with_empty_reserve(self):
        lead = {"id": 4697, "catchTime": 1}
        partner = {"id": 12, "catchTime": 2, "pvp_hp_total": 515, "pvp_speed_total": 324}
        outfit = duel_speed.OUTFIT
        profile = {"outfit": {"clothes": outfit, "fire": 0}}
        team = duel_team.Team("BETA", [lead, partner], {}, profile)
        manager = SimpleNamespace(session=None, move=AsyncMock())
        speed = duel_speed.Speed(manager, team)
        bag = {"active": team.target.copy(), "reserve": []}
        with (
            patch.object(duel_speed, "read", new=AsyncMock(return_value=bag)),
            patch.object(duel_speed.resources, "bags", side_effect=lambda data: data),
            patch("asyncio.sleep", new=AsyncMock()),
        ):
            with self.assertRaisesRegex(ValueError, "outfit not confirmed"):
                await speed.set_outfit(outfit[:-1])
            bag["active"][1] = partner | {"pvp_hp_total": 455, "pvp_speed_total": 264}
            await speed.set_outfit(outfit[:-1])
            bag["active"][1] = partner
            await speed.set_outfit(outfit)


@unittest.skipUnless(os.environ.get("SEERTRACE_BATCH_RUNS"), "requires paired follow-up logs")
class LiveEvidenceTests(unittest.TestCase):
    def test_all_observations(self):
        roots = [Path(p) for p in os.environ["SEERTRACE_BATCH_RUNS"].split(os.pathsep)]
        verified = set()
        for root in roots:
            order = json.loads((root / "schedule.json").read_bytes())["order"]
            _, plans, teams, _ = duel_batch.prepare(
                Path(os.environ["SEERTRACE_DUEL_AUDIT"]),
                Path(os.environ["SEERTRACE_DUEL_HANDOFF"]),
                order,
            )
            if set(plans) <= duel_speed.GROUPS:
                duel_speed.bind(root, plans, teams)
            for folder in sorted(root.glob("??-??-?")):
                if not (folder / "enemy.after.json").is_file():
                    continue
                _, g, n = folder.name.split("-")
                turns = list(duel_evidence.parse(folder, teams[g]))
                self.assertTrue(turns)
                self.assertNotIn((g, n), verified)
                verified.add((g, n))
                if g in ("O0", "O1", "V0", "V2") or g in duel_batch.CONTROL:
                    for turn in turns:
                        for row in duel_evidence.ledger(turn, duel_evidence.reserve(folder)):
                            if row["observed"] is not None:
                                self.assertEqual(row["prediction"], row["observed"])
        self.assertGreaterEqual(len(verified), 16)
