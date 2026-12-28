"""Read the configured pair's own inventory. No room, battle or build operations."""

import argparse
import asyncio
import base64
import importlib
import os
import struct
from datetime import datetime
from functools import cache
from pathlib import Path

from . import accounts, online
from .storage import check, digest, encode

SCHEMA = "seertrace.inventory-source/v1"
REFS = Path(__file__).resolve().parents[1] / "refs"
PET_PARSER = "7ff5013c0ed967bb09df495a2f637f1e873b2da6478aa4bd0bc3cf71d66a410c"
READS = {
    43706: "bags",
    2303: "storage",
    2361: "favorites",
    45543: "positions",
    2301: "detail",
    46160: "marks",
    42399: "items",
    2051: "outfit",
    2052: "title",
    41921: "lineups",
}
# Profile and saved teams include unrelated personal data and share keys.
# Project these three replies in memory, never persist their original bytes.
PROJECTED = {2051, 2052, 41921}
PAGE = 1000
POTIONS = tuple(range(300011, 300021))


def now():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def word(body, offset=0):
    check(offset + 4 <= len(body), "short inventory field")
    return struct.unpack_from(">I", body, offset)[0]


@cache
def parser():
    path = REFS / "PySeer-main/app/seer/petinfo.py"
    check(digest(path.read_bytes()) == PET_PARSER, "unexpected pet parser revision")
    return importlib.import_module("refs.PySeer-main.app.seer.petinfo").parse_full


def pet(body, start=0):
    # The reference short integer reader accepts truncated input. Verify the
    # variable-length section and the entire fixed tail before invoking it.
    check(start + 182 <= len(body), "short pet header")
    n = struct.unpack_from(">H", body, start + 180)[0]
    stop = start + 342 + n * 24
    check(stop <= len(body), "short pet record")
    info, end = parser()(body, start)
    check(end == stop and info["id"] and info["catchTime"], "invalid pet record")
    del info["name"]
    return info, end


def bags(body):
    result, offset = {}, 0
    for location in ("active", "reserve"):
        size = word(body, offset)
        check(size <= 6, "unexpected bag size")
        offset += 4
        result[location] = []
        for _ in range(size):
            data, offset = pet(body, offset)
            result[location].append(data)
    check(offset == len(body), "unexpected bag tail")
    return result


def table(cmd, body):
    width = {2303: 4, 2361: 3, 45543: 4, 46160: 14}[cmd]
    n = word(body)
    if cmd == 46160:
        check(n % width == 0, "partial mark row")
        n //= width
    check(len(body) == 4 + 4 * n * width, "inventory table size mismatch")
    return list(struct.iter_unpack(f">{width}I", body[4:]))


def projection(cmd, body, uid):
    if cmd == 41921:
        n = word(body, 4)
        check(len(body) == 8 + n * 452, "unexpected team layout")
        teams = []
        for off in range(8, len(body), 452):
            teams.append(
                {
                    "id": word(body, off),
                    "slots": list(struct.iter_unpack(">II", body[off + 68 : off + 164])),
                    "clothes": struct.unpack_from(">5I", body, off + 164),
                    "title": word(body, off + 184),
                }
            )
        return {"current": word(body), "teams": teams}
    check(word(body) == uid, "unexpected profile owner")
    if cmd == 2051:
        n = word(body, 73)
        check(len(body) >= 86 + 8 * n, "unexpected outfit layout")
        return {"clothes": [word(body, 77 + 8 * i) for i in range(n)], "fire": body[81 + 8 * n]}
    check(cmd == 2052, "unexpected profile query")
    return {"pet_total_field": word(body, 25), "title": word(body, 49)}


async def collect(session, stream, *, previous=None):
    """Append only allowlisted inventory data. One outstanding query per account."""
    alias = session.alias

    def record(**fields):
        print(encode({"at": now(), **fields}), file=stream, flush=True)

    async def read(cmd, *params, phase="initial"):
        name = READS[cmd]
        await asyncio.sleep(0.22)
        if session.problem:
            raise online.RoomError(session.problem)
        body = await session._request(name, cmd, online._words(*params))
        meta = {"cmd": cmd, "phase": phase, "bytes": len(body), "sha256": digest(body)}
        if cmd in PROJECTED:
            try:
                fields = projection(cmd, body, session.uid)
            except ValueError as error:
                record(**meta, unavailable=str(error))
            else:
                record(**meta, fields=fields)
        else:
            record(**meta, args=params, body=base64.b64encode(body).decode("ascii"))
        return body

    record(
        schema=SCHEMA,
        alias=alias,
        region="CN",
        client_build=None,
        parser=PET_PARSER,
        previous=previous and previous["digest"],
    )
    team = bags(await read(43706))
    roster = {p["catchTime"]: p["id"] for group in team.values() for p in group}
    priority = dict.fromkeys(roster, 2)
    print(alias, "bags", {k: len(v) for k, v in team.items()}, flush=True)

    async def pages(cmd, phase="initial"):
        fingerprints = set()
        for start in range(0, 30000, PAGE):
            params = {
                2303: (start, start + PAGE),
                2361: (),
                45543: (start, start + PAGE - 1),
                46160: (1, 1, start, PAGE),
            }[cmd]
            body = await read(cmd, *params, phase=phase)
            rows = table(cmd, body)
            print(alias, phase, READS[cmd], start, len(rows), flush=True)
            if len(rows) >= PAGE:
                check(digest(body) not in fingerprints, "repeated inventory page")
            fingerprints.add(digest(body))
            yield rows
            if cmd == 2361 or len(rows) < PAGE:
                return
        raise ValueError("inventory paging limit reached")

    for cmd in (2303, 2361, 45543, 46160):
        async for rows in pages(cmd):
            if cmd == 46160:
                continue
            for row in rows:
                key = row[1] if cmd == 45543 else row[2]
                if cmd == 45543 and row[2] == 97:
                    continue  # released pets are not in the usable inventory
                check(key and row[0], "missing pet identity")
                check(roster.setdefault(key, row[0]) == row[0], "conflicting pet identity")
                if len(row) == 4 and row[3] >= 100:
                    priority.setdefault(key, 1)
    for cmd in (2051, 2052):
        await read(cmd, session.uid)
    await read(41921, 0)
    for item in POTIONS:
        await read(42399, 1, item)
    seen = {}
    if previous:
        check(
            previous["alias"] == alias and previous["roster"] == roster,
            "cannot extend a different inventory",
        )
        seen = previous["details"]
    pending = sorted(
        (k for k in roster if k not in seen), key=lambda k: priority.get(k, 0), reverse=True
    )
    print(alias, "instances to check", len(pending), flush=True)
    for i, key in enumerate(pending, 1):
        body = await read(2301, key)
        data, end = pet(body)
        check(end == len(body), "unexpected detail tail")
        check((data["catchTime"], data["id"]) == (key, roster[key]), "detail identity mismatch")
        if i == 1 or i % 200 == 0:
            print(alias, "details", i, "/", len(pending), flush=True)
    await read(43706, phase="final")
    for cmd in (2303, 2361, 45543, 46160):
        async for _ in pages(cmd, "final"):
            pass
    for cmd in (2051, 2052):
        await read(cmd, session.uid, phase="final")
    await read(41921, 0, phase="final")
    record(done=True, instances=len(roster))


async def capture(pair, root, alias=None, previous=None):
    parser()
    server = await online.game_server()
    root.mkdir(parents=True, mode=0o700, exist_ok=False)
    print(root, flush=True)
    for account, peer in [(pair.host, pair.guest), (pair.guest, pair.host)]:
        if alias and alias != account.alias:
            continue
        path = root / f"{account.alias}.jsonl"
        with path.open("x", encoding="utf-8") as stream:
            async with online.connect(account, peer, server) as session:
                await collect(session, stream, previous=previous)
        print(account.alias, "closed", flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--execute", action="store_true", help="sign in and take private snapshots")
    cli.add_argument("--alias", help="limit collection to one account from the pair")
    cli.add_argument("--extend", nargs="+", type=Path, help="prior segments, oldest first")
    args = cli.parse_args()
    os.umask(0o077)
    users, pairs = accounts.inventory(Path(".env"))
    check(len(pairs) == 1, "need exactly one configured pair")
    (pair,) = accounts.select(users, pairs)
    previous = None
    if args.extend:
        from .inventory import load

        previous = load(args.extend)
        check(not previous["closed"], "snapshot already complete")
        check(not args.alias or args.alias == previous["alias"], "wrong snapshot alias")
        args.alias = previous["alias"]
    check(not args.alias or args.alias in (pair.host.alias, pair.guest.alias), "unknown alias")
    if not args.execute:
        print(args.alias or pair.label, "offline preview", list(READS.values()))
        return
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")
    root = Path.home() / "workspace/data/seer-trace/inventories" / stamp
    asyncio.run(capture(pair, root, args.alias, previous))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except (online.RoomError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
