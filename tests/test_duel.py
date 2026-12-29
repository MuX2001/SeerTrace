"""Memory-only tests for the two-seat pilot."""

import asyncio
import io
import os
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from seertrace import duel_events as events
from seertrace import duel_team, online


class TeamTests(unittest.IsolatedAsyncioTestCase):
    async def test_change_and_rollback_after_each_operation(self):
        def pet(key):
            return {"catchTime": key}

        original = {"active": [pet(i) for i in range(1, 7)], "reserve": [pet(8), pet(9)]}
        team = duel_team.Team("A", [pet(70), pet(80)], {}, {})
        active = []
        reserve = []

        def move(cmd, payload):
            if cmd == 2304:
                key, target = struct.unpack(">II", payload)
                self.assertIn(target, (0, 1, 2, 3))
                bag = reserve if target in (2, 3) else active
                if target in (1, 2):
                    bag.append(key)
                else:
                    bag.remove(key)
            else:
                self.assertEqual(cmd, 41462)
                i, key, j, other = struct.unpack(">4I", payload)
                self.assertEqual([active[i - 1], active[j - 1]], [key, other])
                active[i - 1], active[j - 1] = other, key
            self.assertIn(len(active), range(1, 7))

        async def managed():
            return {"active": [pet(i) for i in active], "reserve": [pet(i) for i in reserve]}

        s = SimpleNamespace(problem=None, _send=move, _writer=SimpleNamespace(drain=AsyncMock()))
        with TemporaryDirectory() as tmp, patch.object(duel_team, "DELAY", 0):
            manager = duel_team.Lineup(s, team, original, Path(tmp))
            manager.managed = managed
            for partial in (
                [1, 2, 3, 4, 5, 6],
                [1, 2],
                [1],
                [1, 70],
                [70],
                [80, 70],
                [70, 1, 2],
                [2, 1, 3],
            ):
                active[:] = partial
                reserve[:] = [9]
                await manager.arrange(restore=True)
                self.assertEqual(active, [1, 2, 3, 4, 5, 6])
                self.assertEqual(reserve, [8, 9])
            await manager.arrange()
            self.assertEqual(active, [70, 80])
            self.assertEqual(reserve, [])
            await manager.arrange(restore=True)
            self.assertEqual(active, [1, 2, 3, 4, 5, 6])
            self.assertEqual(reserve, [8, 9])

    async def test_views_only_record_battle_and_wait_for_both(self):
        stream = io.StringIO()
        s = SimpleNamespace(problem=None)
        left = events.View(s, "player", stream)
        right = events.View(s, "enemy", io.StringIO())
        for cmd in (1001, 1002, 2301, 2051, 41313):
            self.assertFalse(left.receive(cmd, 0, b"secret"))
        self.assertEqual(stream.getvalue(), "")
        self.assertFalse(left.receive(45142, 0, b""))
        left.receive(2503, 0, b"roster")
        pair = {"player": left, "enemy": right}
        task = asyncio.create_task(events.wait_pair(pair, 2503))
        await asyncio.sleep(0)
        self.assertFalse(task.done())
        right.receive(2503, 0, b"team")
        self.assertEqual(await task, (2503, {"player": b"roster", "enemy": b"team"}))
        left.receive(2506, 0, b"")
        right.receive(2505, 0, b"")
        with self.assertRaisesRegex(ValueError, "different events"):
            await events.wait_pair(pair, 2505, 2506)

    async def test_no_duplicate_skill_or_submission_after_stop(self):
        sent = []
        session = SimpleNamespace(
            problem=None,
            _send=lambda c, p: sent.append(c),
            _writer=SimpleNamespace(drain=AsyncMock()),
        )
        view = events.View(session, "player", io.StringIO())
        with self.assertRaises(ValueError):
            await view.submit(2405, 10001, turn=1)
        view.receive(2503, 0, b"team")
        await view.submit(2405, 10001, turn=1)
        with self.assertRaises(ValueError):
            await view.submit(2405, 10001, turn=1)
        session.problem = "disconnected"
        with self.assertRaises(online.RoomError):
            await view.submit(2405, 10001, turn=2)
        self.assertEqual(sent, [2405])


class ObservationTests(unittest.TestCase):
    def test_acknowledgement_requires_a_fresh_local_choice(self):
        from seertrace.duel_review import read_window

        def event(cmd, **fields):
            return {"direction": "receive", "cmd": cmd, "bytes": 0, "body": b"x", **fields}

        def script(n):
            return [
                event(2405, direction="submitted", turn=n, skill_id=10001),
                event(2405),
                event(2595),
                event(2505),
            ]

        opening = [event(2504)]
        self.assertEqual(len(read_window(opening + script(1) + script(2))), 2)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            read_window(opening + script(1) + script(2)[:1] + script(2)[2:])
        with self.assertRaisesRegex(ValueError, "stale"):
            read_window(opening + script(1) + script(1))
        with self.assertRaisesRegex(ValueError, "interrupted"):
            read_window(opening + script(1) + [event(2407)] + script(2))

    def test_resource_shortage_is_distinct_from_build_changes(self):
        pet = {
            "id": 32,
            "hp": 10,
            "base_curHp": 10,
            "pvp_curHp": 10,
            "pve_curHp": 10,
            "skills": [{"id": 10001, "pp": 35}],
        }
        tired = pet | {"hp": 0, "skills": [{"id": 10001, "pp": 33}]}
        self.assertTrue(duel_team.same_build(tired, pet))
        self.assertFalse(duel_team.same_build(tired | {"id": 12}, pet))
        for move, pp in [(10001, 36), (10001, -1), (20001, 34)]:
            self.assertFalse(
                duel_team.same_build(tired | {"skills": [{"id": move, "pp": pp}]}, pet)
            )

    def test_rejected_invite_stops_battle_without_disabling_cleanup(self):
        s = SimpleNamespace(problem=None)
        view = events.View(s, "enemy", io.StringIO())
        view.receive(2401, 10033, b"")
        with self.assertRaisesRegex(online.RoomError, "rejected"):
            view.guard()
        self.assertIsNone(s.problem)

    def test_private_history_requires_explicit_mode_and_no_draft(self):
        from seertrace import history

        row = {
            "mode": 6,
            "me": 123,
            "foe": 456,
            "video": b"2001_09_09/123_456_1000000000",
            "finishTm": 1000000008,
            "totalTurn": 2,
        }
        self.assertIsNone(history._target(row))
        self.assertTrue(history._target(row, private_pair=True))
        self.assertEqual(history._parts(row), ["0", "1", "2", "3"])
        self.assertIsNone(history._target(row | {"foe": 666}, private_pair=True))


@unittest.skipUnless(os.getenv("SEERTRACE_DUEL_REVIEW"), "optional local private pilot")
class RecordedPilotTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_reports_reproduce_and_driver_accepts_all_recorded_turns(self):
        from seertrace import duel_match, duel_replay, duel_review, storage

        review = Path(os.environ["SEERTRACE_DUEL_REVIEW"])
        paired = Path(os.environ["SEERTRACE_DUEL_PAIR"])
        workspace = review.parents[2]
        _, teams = duel_team.series(
            Path(os.environ["SEERTRACE_DUEL_AUDIT"]),
            Path(os.environ["SEERTRACE_DUEL_HANDOFF"]),
            workspace / "data/seer-trace/inventories",
        )
        report = storage.decode((review / "summary.json").read_bytes())
        matches = [review.parent / m["folder"] / m["match"] for m in report["matches"]]
        self.assertEqual(len(matches), 8)
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "analysis"
            totals = duel_review.review(matches, teams, out)
            self.assertEqual(totals["accepted_skills"], 32)
            self.assertEqual(totals["paired_history"], 8)
            for f in ("windows.csv", "summary.json"):
                self.assertEqual((review / f).read_bytes(), (out / f).read_bytes())
            with self.assertRaisesRegex(ValueError, "duplicate"):
                duel_review.review(matches[:1] * 2, teams, Path(tmp) / "repeated")
            replays = duel_replay.verify(review, paired, workspace / "data/seer-trace/objects")
            self.assertEqual(replays["rounds"], totals["all_turns"])
            for match in matches:
                await self.recorded_match(
                    teams, match, Path(tmp) / match.name, duel_match, duel_review, storage
                )

    async def recorded_match(self, teams, folder, out, duel_match, duel_review, storage):
        # Feed each session only its own events, stopping at each locally submitted command.
        out.mkdir()
        logs = {s: duel_review.journal(folder / f"{s}.jsonl", s)[0] for s in teams}
        raw = next(r["body"] for r in logs["player"] if r.get("cmd") == 2503)
        owners = duel_review.participant_map(raw, teams)
        views = {}
        cards = {}
        queue = []
        for s, log in logs.items():
            uid = next(k for k, x in owners.items() if s == x)
            cards[s] = storage.decode((folder / f"{s}.card.json").read_bytes())
            session = SimpleNamespace(
                uid=uid, problem=None, _writer=SimpleNamespace(drain=AsyncMock())
            )
            view = events.View(session, s, io.StringIO())
            views[s] = view
            queue.extend(log[next(i for i, r in enumerate(log) if r.get("cmd") == 2503) :])
        queue.sort(key=lambda r: r["clock_ns"])

        def receive():
            while queue and queue[0]["direction"] == "receive":
                row = queue.pop(0)
                views[row["side"]].receive(row["cmd"], row["result"], row.get("body", b""))

        for side, view in views.items():

            def advance(command, body, side=side):
                event = queue.pop(0)
                self.assertEqual(
                    (event["direction"], event["cmd"], event["side"]), ("submitted", command, side)
                )
                if command == 2405:
                    self.assertEqual(body, online._words(event["skill_id"]))
                if command == 2407:
                    self.assertEqual(body, online._words(teams[side].keys[1]))
                receive()

            view.session._send = advance
        receive()
        with patch.object(duel_match.asyncio, "sleep", new=AsyncMock()):
            end = await duel_match.play(views, teams, cards, out, lambda *a, **kw: None)
        self.assertFalse(queue)
        self.assertEqual(end, storage.decode((folder / "end.json").read_bytes()))
