"""In-memory server for paired login, private room lifecycle and failure handling."""

import asyncio
import io
import json
import struct
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from seertrace import online, rooms
from seertrace.accounts import Account, Pair
from seertrace.online import RoomError

PAIR = Pair(Account("A", 12345601, "privateA"), Account("B", 12345602, "privateB"))
SECOND = Pair(Account("C", 12345603, "privateC"), Account("D", 12345604, "privateD"))
EMPTY = (0,) * 7


def words(*args):
    return struct.pack(f">{len(args)}I", *args)


def packet(command, uid, body, result=0, version=62):
    return struct.pack(">IBIII", 17 + len(body), version, command, uid, result) + body


class Lobby:
    """Answer the restricted command set and keep independent state for each seat."""

    def __init__(self):
        self.readers = {}
        self.seats = {}
        self.owners = {}
        self.calls = []
        self.closed = []
        self.auth = Mock(return_value="af" * 16)
        self.join_allowed = True

    async def connection(self, ip, port):
        reader = asyncio.StreamReader()
        writer = Mock(drain=AsyncMock(), wait_closed=AsyncMock())

        def write(data):
            size, _, command, uid, _ = struct.unpack_from(">IBIII", data)
            assert size == len(data)
            self.readers[uid] = reader
            writer.close.side_effect = lambda: self.closed.append(uid)
            self.calls.append((uid, command))
            body = data[17:]
            if command == 1001:
                assert body[:16] == b"\xaf" * 16
                assert struct.unpack_from(">I", body, 80) == (1801,)
                reader.feed_data(packet(command, uid, bytes(200), result=12900))
            elif command == 1002:
                reader.feed_data(packet(command, uid, words(100)))
            elif command == 41228:
                assert body in (words(100), words(101))
            elif command == 41313:
                assert not body
                reader.feed_data(packet(command, uid, words(0)))
            elif command == 46046:
                assert body == words(7, 3314, 3315, 3313, 3316, 3317, 3318, 3312)
                reader.feed_data(packet(command, uid, words(7, *self.seats.get(uid, EMPTY))))
            elif command == 45135:
                assert body == words(1, 1, 0, 2)
                room = 732410 + len(self.owners)
                self.owners[room] = uid
                self.seats[uid] = (0, room, 1, 0, 1, 2, 0)
                reader.feed_data(packet(command, uid, words(room, 0, 0, 0)))
            elif command == 45136:
                action, number = struct.unpack(">II", body)
                if action == 1:
                    if not self.join_allowed:
                        reader.feed_data(packet(command, uid, b"", result=1940033))
                        return
                    host = self.owners[number]
                    self.seats[uid] = (host, number, 2, 0, 1, 2, 1)
                    self.seats[host] = (uid, number, 1, 0, 1, 2, 1)
                    self.readers[host].feed_data(packet(45141, host, words(4, uid, 0), version=19))
                    reader.feed_data(packet(command, uid, words(host), version=19))
                else:
                    peer, room, role, *_ = self.seats[uid]
                    assert action == (5 if role == 1 else 2) and number == 0
                    self.seats[uid] = EMPTY
                    if role == 2:
                        self.readers[peer].feed_data(packet(45140, peer, words(0, 0, 1)))
                        self.seats[peer] = (0, room, 1, 0, 1, 2, 0)
                    reader.feed_data(packet(command, uid, words(0), version=21))
            else:
                raise AssertionError("unexpected command")

        writer.write.side_effect = write
        return reader, writer


class RoomTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.lobby = Lobby()
        self.enterContext(patch.object(online, "game_server", return_value=(1801, "test", 1)))
        self.enterContext(patch("asyncio.open_connection", side_effect=self.lobby.connection))
        self.enterContext(
            patch.object(online, "_library", return_value=(self.lobby.auth, lambda *_: 0))
        )

    async def test_single_history_session_no_rooms_or_peer(self):
        async with online.connect(PAIR.guest, None, await online.game_server()) as session:
            self.assertEqual(await session.history(), words(0))
        self.assertEqual(self.lobby.closed, [PAIR.guest.uid])
        self.assertEqual(
            self.lobby.calls, [(PAIR.guest.uid, cmd) for cmd in (1001, 1002, 41228, 41313)]
        )

    async def test_pair_hold_time_checks_and_ordered_release(self):
        events = []
        async with rooms.open_room(PAIR) as room:
            self.assertEqual(room.number, 732410)
            for uid, reader in self.lobby.readers.items():
                reader.feed_data(packet(1002, uid, words(101)))
            await room.hold(0.01, 30, lambda event, **kw: events.append(event))
        self.assertEqual(events, ["heartbeat"])
        self.assertEqual(self.lobby.auth.call_count, 2)
        for account in (PAIR.host, PAIR.guest):
            self.assertEqual(self.lobby.calls.count((account.uid, 41228)), 2)
            self.assertEqual(self.lobby.seats[account.uid], EMPTY)
        self.assertEqual(
            [uid for uid, cmd in self.lobby.calls if cmd == 45136],
            [PAIR.guest.uid, PAIR.guest.uid, PAIR.host.uid],
        )
        self.assertEqual(self.lobby.closed, [PAIR.guest.uid, PAIR.host.uid])

    async def test_do_not_touch_existing_room(self):
        self.lobby.seats[PAIR.guest.uid] = (0, 4242, 1, 0, 1, 2, 0)
        with self.assertRaisesRegex(RoomError, "already in a room"):
            async with rooms.open_room(PAIR):
                self.fail()
        self.assertFalse(any(cmd in (45135, 45136) for _, cmd in self.lobby.calls))
        self.assertEqual(len(self.lobby.closed), 2)

    async def test_join_rejected_releases_host(self):
        self.lobby.join_allowed = False
        with self.assertRaisesRegex(RoomError, "join room rejected"):
            async with rooms.open_room(PAIR):
                self.fail()
        self.assertEqual(self.lobby.seats[PAIR.host.uid], EMPTY)
        self.assertEqual(len(self.lobby.closed), 2)

    async def test_same_number_is_insufficient(self):
        async with rooms.open_room(PAIR) as room:
            for peer, rules, ready in [(777, 0, 1), (room.host.uid, 1, 1), (room.host.uid, 0, 2)]:
                self.lobby.seats[room.guest.uid] = (peer, room.number, 2, rules, 1, 2, ready)
                with self.assertRaisesRegex(RoomError, "wrong room"):
                    await room.verify()

    async def test_unexpected_guest_wakes_hold(self):
        with self.assertRaisesRegex(RoomError, "unexpected participant"):
            async with rooms.open_room(PAIR) as room:
                reader = self.lobby.readers[PAIR.host.uid]
                reader.feed_data(packet(45141, PAIR.host.uid, words(4, 999, 0)))
                await asyncio.wait_for(room.hold(), 1)
        self.assertEqual(len(self.lobby.closed), 2)

    async def test_disconnect_wakes_hold_and_still_releases_host(self):
        with self.assertRaisesRegex(RoomError, "connection lost"):
            async with rooms.open_room(PAIR) as room:
                self.lobby.readers[PAIR.guest.uid].feed_eof()
                await asyncio.wait_for(room.hold(), 1)
        self.assertEqual(self.lobby.seats[PAIR.host.uid], EMPTY)
        self.assertEqual(len(self.lobby.closed), 2)

    async def test_cancel_cleans_up_both_sessions(self):
        paired = asyncio.Event()

        async def run():
            async with rooms.open_room(PAIR) as room:
                paired.set()
                await room.hold()

        task = asyncio.create_task(run())
        await asyncio.wait_for(paired.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(list(self.lobby.seats.values()), [EMPTY, EMPTY])

    async def test_interrupt_while_creating_closes_only_confirmed_room(self):
        created, ack = asyncio.Event(), asyncio.Event()
        original = online.Session.create

        async def delayed(session):
            number = await original(session)
            created.set()
            await ack.wait()
            return number

        async def run():
            async with rooms.open_room(PAIR):
                self.fail("cancelled before join")

        with patch.object(online.Session, "create", delayed):
            task = asyncio.create_task(run())
            await asyncio.wait_for(created.wait(), 1)
            task.cancel()
            ack.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(self.lobby.seats, {PAIR.host.uid: EMPTY})
        self.assertEqual(len(self.lobby.closed), 2)

    async def batch(self):
        output = io.StringIO()
        args = SimpleNamespace(show_room=False, duration=0.05, interval=30)
        with redirect_stdout(output):
            result = await rooms._batch([PAIR, SECOND], args)
        text = output.getvalue()
        for secret in ("1234560", "private", "afaf", "732410"):
            self.assertNotIn(secret, text)
        return result, [json.loads(line) for line in text.splitlines()]

    async def test_independent_pairs(self):
        result, events = await self.batch()
        self.assertEqual(result, 0)
        self.assertEqual(len(self.lobby.owners), 2)
        self.assertEqual(len(self.lobby.closed), 4)
        for label in ("A:B", "C:D"):
            self.assertEqual(
                [event["event"] for event in events if event["pair"] == label],
                ["online", "online", "paired", "heartbeat", "released", "released", "closed"],
            )

    async def test_failed_login_is_not_retried_or_exposed(self):
        self.lobby.auth.side_effect = [
            "af" * 16,
            RuntimeError("12345602 privateB afaf"),
            "af" * 16,
            "af" * 16,
        ]
        result, events = await self.batch()
        self.assertEqual(result, 1)
        self.assertEqual(self.lobby.auth.call_count, 4)
        self.assertEqual(len(self.lobby.closed), 3)
        self.assertEqual(events[1]["event"], "error")
        self.assertIn("sign-in failed", events[1]["reason"])
        self.assertEqual(events[-1], {"event": "closed", "pair": "C:D"})

    async def test_truncated_or_oversize_message(self):
        reader = asyncio.StreamReader()
        reader.feed_data(struct.pack(">IBIII", 1 << 30, 62, 1001, 0, 0))
        with self.assertRaises(RoomError):
            await online._read(reader)
        reader.feed_data(packet(46046, 0, words(1))[:-1])
        reader.feed_eof()
        with self.assertRaises(asyncio.IncompleteReadError):
            await online._read(reader)

    def test_server_list_uses_complete_public_entries(self):
        entry = struct.pack(">II16sH4x", 1801, 0, b"8.8.8.8", 1220)
        self.assertEqual(online._choose_server(words(1) + entry), (1801, "8.8.8.8", 1220))
        for invalid in [
            words(0),
            words(2) + entry,
            words(1) + entry.replace(b"8.8.8.8", b"0.0.0.0"),
        ]:
            with self.assertRaises(RoomError):
                online._choose_server(invalid)
