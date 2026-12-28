"""Two independent views of a consented room. No sign-in or general packet logging."""

import asyncio
import base64
import time

from . import online, pilot, unity
from .storage import check, digest, encode

# Only a small set of game events can enter the observation log.
EVENTS = {
    45142,
    45140,
    2401,
    2402,
    2403,
    2404,
    2405,
    2406,
    2407,
    2501,
    2502,
    2503,
    2504,
    2505,
    2506,
    2595,
    2596,
}
BODIES = {2503, 2504, 2505, 2506, 2407, 2595, 2596, 2405, 2406}
BARRIERS = {2503, 2504, 2505, 2506, 2407, 2406}


class View:
    def __init__(self, session, side, stream):
        self.session, self.side, self.stream = session, side, stream
        self.queue = asyncio.Queue(maxsize=128)
        self.received = []
        self.submitted = []
        self.exiting = False
        self.rejection = None
        self.ready = False
        self.started = self.ended = False

    def log(self, **fields):
        print(
            encode(dict(at=pilot.now(), clock_ns=time.monotonic_ns(), side=self.side, **fields)),
            file=self.stream,
            flush=True,
        )

    def receive(self, command, result, body):
        if command not in EVENTS:
            return False
        log = {"cmd": command, "result": result, "bytes": len(body), "sha256": digest(body)}
        if command in BODIES:
            log["body"] = base64.b64encode(body).decode("ascii")
        self.log(direction="receive", **log)
        if command == 45140:
            return self.exiting or self.ended
        if command == 45142 and not self.ready:
            return False
        if result > 1000 or command == 2402:
            self.rejection = f"{self.side} battle event {command} rejected ({result})"
            return True
        if command in (2406, 2407) and not body:
            return True
        if self.queue.full():
            self.session._stop("battle event overflow")
            return True
        if command == 2503:
            self.started = True
        if command == 2506:
            self.ended = True
        self.received.append((command, body))
        self.queue.put_nowait((command, body))
        return True

    def guard(self):
        if self.rejection:
            raise online.RoomError(self.rejection)
        if self.session.problem:
            raise online.RoomError(self.session.problem)

    async def wait(self, allowed, timeout=15):
        end = asyncio.get_running_loop().time() + timeout
        while True:
            self.guard()
            remaining = end - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise online.RoomError(f"{self.side} timeout waiting for {sorted(allowed)}")
            try:
                cmd, data = await asyncio.wait_for(self.queue.get(), min(0.25, remaining))
            except TimeoutError:
                continue
            if cmd in allowed:
                return cmd, data
            check(cmd not in BARRIERS, f"{self.side} unexpected event {cmd}")

    async def submit(self, cmd, *params, turn=None, slot=None):
        self.guard()
        check(cmd in (2401, 2404, 2405, 2406, 2407) and not self.ended, "invalid battle operation")
        if cmd == 2401:
            check(
                self.ready and not self.started and params == (self.session.peer, 2),
                "invalid invitation",
            )
        else:
            check(self.started, "missing battle roster")
        if cmd == 2405:
            check(
                len(params) == 1
                and params[0]
                in (
                    10001,
                    20001,
                    10002,
                    10003,
                    10005,
                    10008,
                    10009,
                    20035,
                    38567,
                    38566,
                    38570,
                    38571,
                    38572,
                    29469,
                    28906,
                    37683,
                    37684,
                    37685,
                    36235,
                    36236,
                    29269,
                    29270,
                    10054,
                    10018,
                    37615,
                    38274,
                    38275,
                    38568,
                    29465,
                    38553,
                    38551,
                    29215,
                    29216,
                    38173,
                    38171,
                )
                and turn == len(self.submitted) + 1,
                "unexpected skill or turn",
            )
        elif cmd == 2406:
            check(
                self.side == "player"
                and turn == 2
                and self.submitted == [10001]
                and len(params) == 3
                and params[1:] == (300079, 0),
                "unexpected item",
            )
        elif cmd == 2407 and turn is not None:
            check(
                slot in (1, 2) and turn == len(self.submitted) + 1 and len(params) == 1,
                "unexpected switch or turn",
            )
        self.session._send(cmd, online._words(*params))
        await self.session._writer.drain()
        event = {"cmd": cmd, "turn": turn}
        if cmd == 2405:
            self.submitted.append(params[0])
            event["skill_id"] = params[0]
        elif cmd == 2406:
            self.submitted.append({"item_id": params[1]})
            event["item_id"] = params[1]
        elif cmd == 2407 and turn is not None:
            self.submitted.append({"slot": slot})
            event["slot"] = slot
        self.log(direction="submitted", **event)


async def wait_pair(views, *commands, timeout=15):
    tasks = [asyncio.create_task(v.wait(commands, timeout)) for v in views.values()]
    try:
        results = await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    check(len({cmd for cmd, _ in results}) == 1, "battle screens at different events")
    return results[0][0], {side: row[1] for side, row in zip(views, results, strict=True)}


def roster(raw, owners, teams, perspective):
    # Live teams can have two members. Keep the archive reader strict for ranked replays.
    src = unity.Reader(raw)
    mode, kind, sides, pets = unity._roster(src, sizes=(2,))
    src.done()
    check(set(sides) == set(owners), "wrong participants")
    out = {}
    for (uid, key), p in pets.items():
        side = owners[uid]
        wanted = teams[side].target[p["slot"] - 1]
        check(
            key == wanted["catchTime"] and p["pet_id"] == wanted["id"] and p["level"] == 100,
            "wrong participant or lineup",
        )
        check(
            p["hp"] == p["max_hp"] == wanted["pvp_curHp"]
            and (
                side != perspective
                or (
                    p["stats"]["spd"] == wanted["pvp_speed_total"]
                    and p.get("pp") == {str(m["id"]): m["pp"] for m in wanted["skills"] if m["id"]}
                )
            ),
            "invalid initial resources",
        )
        out.setdefault(side, []).append(p)
    return {"mode": mode, "fight_type": kind, "sides": out}


def opening(raw, owners, teams):
    src = unity.Reader(raw)
    src.take(8)
    out = {}
    for _ in range(2):
        uid, key, pid, values = unity._start(src)
        check(uid in owners and owners[uid] not in out, "unexpected opening actor")
        side = owners[uid]
        p = teams[side].target[0]
        check(
            (p["catchTime"], p["id"]) == (key, pid) and values["hp"] == values["max_hp"] > 0,
            "unexpected or damaged starter",
        )
        out[side] = dict(pet_id=pid, **values)
    src.done()
    return out


def settlement(raw, owners, teams, active, turn):
    candidates = []
    for size in (44, 48):
        s = unity.Reader(raw)
        try:
            blocks = [unity._attack(s, size) for _ in range(2)]
            s.done()
        except ValueError:
            continue
        candidates.append(blocks)
    check(len(candidates) == 1, "unsupported or ambiguous settlement")
    rows = []
    for uid, key, n, fields, state in candidates[0]:
        check(n == turn and uid in owners, "unexpected turn or side")
        side = owners[uid]
        slot = active[side]
        check(teams[side].keys[slot] == key, "wrong active instance")
        rows.append(dict(side=side, slot=slot + 1, **(fields | state)))
    check({r["side"] for r in rows} == set(owners.values()), "missing side")
    return rows


def replacement(raw, owners, teams, slot=1):
    src = unity.Reader(raw)
    uid, key, pid, state = unity._change(src)
    src.done()
    check(uid in owners, "unexpected replacement actor")
    side = owners[uid]
    check(
        key == teams[side].keys[slot] and pid == teams[side].target[slot]["id"] and state["hp"] > 0,
        "unexpected replacement",
    )
    return dict(side=side, pet_id=pid, **state)


def ending(raw, owners):
    src = unity.Reader(raw)
    kind = src.word(1)
    reason, uid = src.words(2)
    check(uid == 0 or uid in owners, "unexpected ending actor")
    return {"kind": kind, "reason": reason, "winner": owners.get(uid)}


def item(raw, owners):
    src = unity.Reader(raw)
    uid, item_id, hp, delta, turn = src.words(5)
    src.done()
    check(owners.get(uid) == "player" and item_id == 300079, "unexpected item actor")
    return {
        "side": "player",
        "item_id": item_id,
        "hp_raw": hp,
        "delta_raw": delta,
        "turn_raw": turn,
    }
