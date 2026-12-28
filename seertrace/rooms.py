"""Pair authorized test accounts in unready, numbered traditional free rooms."""

import asyncio
import signal
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from . import accounts, online, storage
from .online import RoomError, Seat


@dataclass(repr=False)
class Room:
    host: online.Session
    guest: online.Session
    number: int

    def check_connections(self):
        for session in (self.host, self.guest):
            if session.problem:
                raise RoomError(session.problem)

    async def verify(self):
        self.check_connections()
        for role, session in enumerate((self.host, self.guest), start=1):
            actual = await session.seat()
            if actual != Seat(session.peer, self.number, role, 0, 1, 2, 1):
                raise RoomError(f"{session.alias} wrong room, participant, rules or ready state")
        self.check_connections()

    async def hold(self, duration=0, interval=30, report=None):
        """Reconfirm both seats after every interval and at the requested end."""
        if duration < 0 or interval <= 0:
            raise ValueError("invalid duration or interval")
        clock = asyncio.get_running_loop().time
        start = clock()
        watches = [asyncio.create_task(s.changed.wait()) for s in (self.host, self.guest)]
        try:
            while True:
                delay = min(interval, max(0, start + duration - clock())) if duration else interval
                await asyncio.wait(watches, timeout=delay, return_when=asyncio.FIRST_COMPLETED)
                await self.verify()
                elapsed = clock() - start
                if report:
                    report("heartbeat", seconds=round(elapsed, 1))
                if duration and elapsed >= duration:
                    return
        finally:
            for watch in watches:
                watch.cancel()
            await asyncio.gather(*watches, return_exceptions=True)


async def _release(session, number, host, report):
    # Never dismantle a preexisting room, or close a new room after losing this one.
    current = await session.seat()
    if current.number:
        if current.number != number or current.role != (1 if host else 2):
            raise RoomError(f"{session.alias} changed rooms, skipped exit")
        await session.leave(host)
        if (await session.seat()).number:
            raise RoomError(f"{session.alias} exit not confirmed")
    if report:
        report("released", account=session.alias)


async def _create(host, stack, report):
    # An interrupt can arrive after the server has created the room but before
    # we know its number. Finish this bounded exchange so exit can target it.
    request = asyncio.create_task(host.create())
    try:
        number = await asyncio.shield(request)
    except asyncio.CancelledError:
        number = await request
        await _release(host, number, True, report)
        raise
    stack.push_async_callback(_release, host, number, True, report)
    return number


@asynccontextmanager
async def open_room(pair: accounts.Pair, report=None):
    """Yield two independently authenticated sessions after reciprocal verification."""
    server = await online.game_server()
    async with AsyncExitStack() as stack:

        async def login(account, peer):
            session = await stack.enter_async_context(online.connect(account, peer, server))
            if (await session.seat()).number:
                raise RoomError(f"{account.alias} already in a room")
            if report:
                report("online", account=account.alias)
            return session

        host = await login(pair.host, pair.guest)
        guest = await login(pair.guest, pair.host)
        if host.problem or guest.problem:
            raise RoomError(host.problem or guest.problem)
        number = await _create(host, stack, report)
        if await host.seat() != Seat(0, number, 1, 0, 1, 2, 0):
            raise RoomError("expected an empty, numbered traditional room")
        room = Room(host, guest, number)
        room.check_connections()
        # Also inspect the guest after an interrupted or rejected join.
        stack.push_async_callback(_release, guest, number, False, report)
        await guest.join(number)
        await room.verify()
        yield room


def add_parser(commands):
    parser = commands.add_parser("rooms", help=__doc__, description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--list", action="store_true", help="check file and show aliases offline"
    )
    selection.add_argument(
        "--pair", action="append", metavar="HOST:GUEST", help="repeat for a batch"
    )
    selection.add_argument("--all", action="store_true", help="select every configured pair")
    parser.add_argument("--execute", action="store_true", help="connect, otherwise only show plan")
    parser.add_argument("--duration", type=int, default=0, help="seconds in room, 0 until stopped")
    parser.add_argument("--interval", type=int, default=30, help="seconds between status checks")
    parser.add_argument("--show-room", action="store_true", help="include the private room number")


def _emit(**row):
    print(storage.encode(row), flush=True)


async def _run(pair, args, startup):
    def report(event, **fields):
        _emit(event=event, pair=pair.label, **fields)

    try:
        async with AsyncExitStack() as stack:
            # Serialize sign-ins. Verified rooms run and heartbeat independently.
            async with startup:
                room = await stack.enter_async_context(open_room(pair, report))
            report("paired", **({"room": room.number} if args.show_room else {}))
            await room.hold(args.duration, args.interval, report)
        report("closed")
        return True
    except asyncio.CancelledError:
        report("stopped")
        raise
    except RoomError as exc:
        report("error", reason=str(exc))
    except Exception:  # noqa: BLE001 - isolate provider failures across pairs
        # No library errors, server messages or tracebacks in the CLI.
        report("error", reason="unexpected session failure")
    return False


async def _batch(pairs, args):
    startup = asyncio.Lock()
    loop = asyncio.get_running_loop()
    if sys.platform != "win32":
        loop.add_signal_handler(signal.SIGTERM, asyncio.current_task().cancel)
    try:
        results = await asyncio.gather(*(_run(pair, args, startup) for pair in pairs))
        return 0 if all(results) else 1
    finally:
        if sys.platform != "win32":
            loop.remove_signal_handler(signal.SIGTERM)


def main(args):
    inventory, defaults = accounts.inventory(args.env_file)
    if args.list:
        if args.execute:
            raise ValueError("--list is offline, omit --execute")
        pairs = accounts.select(inventory, defaults) if defaults else []
        _emit(accounts=list(inventory), pairs=[p.label for p in pairs])
        return 0
    pairs = accounts.select(inventory, args.pair or defaults)
    if args.duration < 0 or not 10 <= args.interval <= 120:
        raise ValueError("need nonnegative duration and interval between 10 and 120 seconds")
    if not args.execute:
        _emit(
            execute=False,
            pairs=[p.label for p in pairs],
            duration=args.duration,
            interval=args.interval,
        )
        return 0
    if len(pairs) > 1 and not (args.all or args.pair):
        raise ValueError("use --all for multiple configured pairs or select --pair HOST:GUEST")
    try:
        return asyncio.run(_batch(pairs, args))
    except (KeyboardInterrupt, asyncio.CancelledError):
        return 130
