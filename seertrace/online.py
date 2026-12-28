"""CN Unity sessions for private rooms and read-only account queries."""

import asyncio
import contextlib
import hashlib
import importlib
import ipaddress
import platform
import random
import re
import struct
from dataclasses import dataclass
from pathlib import Path
from urllib.request import urlopen

from .accounts import Account

_GATE = "https://seer-login-ip.61.com/unity-ip.txt"
_HEADER = struct.Struct(">IBIII")
_SERVER = struct.Struct(">II16sH4x")
_TIMEOUT = 12
_LOGIN = 1001
_TIME, _TIME_CHECK = 1002, 41228
_CREATE, _ENTER_EXIT, _QUIT, _ARRIVAL, _READY = 45135, 45136, 45140, 45141, 45142
_VALUES = 46046
# Room panel order, omitting the unrelated rating field.
_ROOM_KEYS = (3314, 3315, 3313, 3316, 3317, 3318, 3312)


class RoomError(Exception):
    """Safe diagnostic. Never include peer data, raw exceptions or credentials."""


@dataclass(frozen=True, repr=False)
class Seat:
    rival: int
    number: int
    role: int
    rules: int
    mode: int
    matching: int
    step: int


def _library():
    # Only the supplied PySeer library. Its web entry point logs authentication
    # material and changes the lineup on login, and must never be started here.
    root = Path(__file__).resolve().parents[1] / "refs/PySeer-main/app/seer"
    names = ("__init__.py", "algorithm.py", "misc.py", "packet.py", "session.py")
    try:
        digest = hashlib.sha256(b"".join((root / name).read_bytes() for name in names))
        if digest.hexdigest() != "09753b47c57b882c71bc0f0a44a1dfee85a57b8ca5d6c215975bebb150108689":
            raise RoomError("unexpected PySeer revision")
        prefix = "refs.PySeer-main.app.seer"
        packet = importlib.import_module(prefix + ".packet")
        auth = importlib.import_module(prefix + ".session")
        return auth.get_session, packet.compute_result
    except (OSError, ImportError):
        raise RoomError("need the pinned refs/PySeer-main tree, see docs/rooms.md") from None


def _words(*values):
    return struct.pack(f">{len(values)}I", *values)


async def _read(reader):
    size, version, command, user, result = _HEADER.unpack(await reader.readexactly(_HEADER.size))
    if not _HEADER.size <= size <= 8 * 1024 * 1024:
        raise RoomError("invalid message length")
    body = await reader.readexactly(size - _HEADER.size)
    return version, command, user, result, body


def _endpoint(ip, port):
    address = ipaddress.IPv4Address(ip)
    if not address.is_global or address.is_multicast or not 0 < port < 65536:
        raise RoomError("invalid server address")
    return str(address), port


def _gateway():
    with urlopen(_GATE, timeout=_TIMEOUT) as response:
        entries = response.read(8192).decode("ascii").strip().strip("|").split("|")
    host, port = random.choice(entries).strip().split(":")
    return _endpoint(host, int(port))


def _choose_server(body):
    count = int.from_bytes(body[:4], "big")
    if not count or len(body) != 4 + count * _SERVER.size:
        raise RoomError("invalid server list")
    choices = []
    for number, _, raw, port in _SERVER.iter_unpack(body[4:]):
        if 1800 <= number <= 1900:
            choices.append((number, *_endpoint(raw.split(b"\0")[0].decode("ascii"), port)))
    if not choices:
        raise RoomError("no CN game server available")
    return random.choice(choices)


async def game_server():
    """Use the same game server for both accounts, before handling credentials."""
    try:
        async with asyncio.timeout(_TIMEOUT):
            gate = await asyncio.to_thread(_gateway)
            reader, writer = await asyncio.open_connection(*gate)
            try:
                body = _words(1800, 1900, 0)
                writer.write(_HEADER.pack(_HEADER.size + len(body), 0x31, 106, 0, 0) + body)
                await writer.drain()
                _, command, _, result, body = await _read(reader)
                if command != 106 or result > 1000:
                    raise RoomError("server list request rejected")
                return _choose_server(body)
            finally:
                writer.close()
                await writer.wait_closed()
    except (ValueError, OSError, EOFError):
        raise RoomError("cannot retrieve CN game server list") from None


def _login_body(session, number):
    if not isinstance(session, str) or not re.fullmatch(r"[a-fA-F0-9]{32}", session):
        raise RoomError("invalid sign-in response")
    return struct.pack(
        ">16s64sII16sIIII32s32s192x64s64xI",
        bytes.fromhex(session),
        b"taomee",
        number,
        1,
        b"PC",
        10000,
        1,
        1,
        2,
        b"unity_app_taomee",
        b"com.taomee.seer.mobile",
        (platform.system() + "Player").encode("ascii"),
        0,
    )


class Session:
    """One reader and one outstanding request per TCP stream."""

    def __init__(self, account, peer, reader, writer, sequence):
        self.alias = account.alias
        self.uid = account.uid
        self.peer = peer.uid if peer is not None else None
        self._writer = writer
        self._sequence = sequence
        self._last = 0
        self._pending = None
        self._logged_in = False
        # Only the explicit numbered-room pilot installs an event receiver.
        self.duel = None
        self.problem = None
        self.changed = asyncio.Event()
        self._listener = asyncio.create_task(self._listen(reader))

    def _send(self, command, body):
        self._last = self._sequence(self._last, body, f"{command:08x}") & 0xFFFFFFFF
        header = _HEADER.pack(_HEADER.size + len(body), 0x31, command, self.uid, self._last)
        self._writer.write(header + body)

    def _stop(self, reason):
        if not self.problem:
            self.problem = f"{self.alias} {reason}"
        self.changed.set()

    async def _listen(self, reader):
        try:
            while True:
                version, command, uid, result, body = await _read(reader)
                if command == _LOGIN and self._logged_in:
                    self._stop("session replaced")
                    return
                if command == 41457:
                    self._stop("server maintenance")
                    return
                if command == _TIME and self._logged_in and result <= 1000:
                    self._send(_TIME_CHECK, body)
                    await self._writer.drain()
                if self.duel is not None and self.duel.receive(command, result, body):
                    pass
                elif command == _QUIT:
                    self._stop("room closed or peer left")
                elif command == _READY:
                    self._stop("unexpected ready state")
                elif command == _ARRIVAL and (
                    self.peer is None or body[:8] != _words(4, self.peer)
                ):
                    self._stop("unexpected participant")
                if self._pending and command == self._pending[0] and version != 1:
                    future = self._pending[1]
                    if not future.done():
                        future.set_result((uid, result, body))
        except (OSError, EOFError):
            self._stop("connection lost")
        except (RoomError, ValueError, struct.error):
            self._stop("invalid server message")
        finally:
            if self._pending and not self._pending[1].done():
                self._pending[1].set_result(None)

    async def _request(self, name, command, body=b""):
        if self._listener.done():
            raise RoomError(self.problem or f"{self.alias} disconnected")
        if self._pending:
            raise RoomError(f"{self.alias} already has a pending request")
        future = asyncio.get_running_loop().create_future()
        self._pending = command, future
        try:
            async with asyncio.timeout(_TIMEOUT):
                self._send(command, body)
                await self._writer.drain()
                reply = await future
                if reply is None:
                    raise RoomError(self.problem or f"{self.alias} disconnected")
                uid, result, data = reply
                if command == _LOGIN:
                    if uid != self.uid or len(data) < 100:
                        raise RoomError(f"{self.alias} game login rejected")
                    self._last = result
                    self._logged_in = True
                elif result > 1000:
                    raise RoomError(f"{self.alias} {name} rejected (code {result})")
                return data
        except (OSError, TimeoutError):
            raise RoomError(f"{self.alias} {name} connection error or timeout") from None
        finally:
            self._pending = None

    async def login(self, body):
        await self._request("login", _LOGIN, body)
        await self._request("time sync", _TIME)

    async def history(self):
        """Single combined history list for the signed-in account. No target UID."""
        return await self._request("history", 41313)

    async def seat(self):
        body = await self._request("room status", _VALUES, _words(len(_ROOM_KEYS), *_ROOM_KEYS))
        if len(body) != 4 * (len(_ROOM_KEYS) + 1) or body[:4] != _words(len(_ROOM_KEYS)):
            raise RoomError(f"{self.alias} invalid room status")
        return Seat(*struct.unpack_from(">7I", body, 4))

    async def create(self):
        # Traditional free room, no rule overrides, join by number only.
        body = await self._request("create room", _CREATE, _words(1, 1, 0, 2))
        number = int.from_bytes(body[:4], "big")
        if len(body) < 16 or not number:
            raise RoomError(f"{self.alias} missing room number")
        return number

    async def join(self, number):
        body = await self._request("join room", _ENTER_EXIT, _words(1, number))
        if body[:4] != _words(self.peer):
            raise RoomError(f"{self.alias} host not confirmed")

    async def leave(self, host):
        await self._request("leave room", _ENTER_EXIT, _words(5 if host else 2, 0))

    async def close(self):
        self._listener.cancel()
        self._writer.close()
        with contextlib.suppress(asyncio.CancelledError):
            await self._listener
        with contextlib.suppress(OSError, TimeoutError):
            await asyncio.wait_for(self._writer.wait_closed(), 2)


@contextlib.asynccontextmanager
async def connect(account: Account, peer: Account | None, server):
    get_session, sequence = _library()
    number, ip, port = server
    try:
        token = await asyncio.to_thread(
            get_session, str(account.uid), account.password, timeout=_TIMEOUT
        )
        body = _login_body(token, number)
        del token
    except Exception as exc:  # noqa: BLE001 - never expose a provider's authentication error
        # The library can embed the full authentication response in an exception.
        # Only return a closed set of diagnostic categories.
        if isinstance(exc, OSError):
            reason = "transport or HTTP error"
        elif isinstance(exc, RuntimeError) and re.search("验证码|安全验证|二次验证", str(exc)):
            reason = "verification required in official client"
        elif isinstance(exc, RuntimeError) and re.search("频繁|过于频|稍后再|次数过多", str(exc)):
            reason = "temporarily limited, stop and wait"
        else:
            reason = "check official client"
        raise RoomError(f"{account.alias} sign-in failed, {reason}") from None
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), _TIMEOUT)
    except OSError:
        raise RoomError(f"{account.alias} game server unavailable") from None
    session = Session(account, peer, reader, writer, sequence)
    try:
        await session.login(body)
        del body
        yield session
    finally:
        await session.close()
