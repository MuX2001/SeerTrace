"""Run a bounded, paired trial. Both clients remain connected for the whole series."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager

from . import duel_events as events
from . import online, pilot, rooms
from .duel_team import DELAY
from .model import SIDES
from .storage import check, digest


@asynccontextmanager
async def paired(sessions, creator, out):
    visitor = next(s for s in SIDES if s != creator)
    host, guest = sessions[creator], sessions[visitor]
    check(
        host.peer == guest.uid and guest.peer == host.uid and host.uid != guest.uid, "unbound peer"
    )
    async with AsyncExitStack() as stack:
        views = {}
        for side, s in sessions.items():
            check(
                not s.duel and not s.problem and not (await s.seat()).number, "session unavailable"
            )
            stream = stack.enter_context((out / f"{side}.jsonl").open("x", encoding="utf-8"))
            s.duel = views[side] = events.View(s, side, stream)
            stack.callback(setattr, s, "duel", None)
        async with AsyncExitStack() as seats:
            number = await rooms._create(host, seats, None)
            room = rooms.Room(host, guest, number)
            try:
                check(
                    (await host.seat()) == online.Seat(0, number, 1, 0, 1, 2, 0),
                    "wrong room type or occupied",
                )
                seats.push_async_callback(rooms._release, guest, number, False, None)
                await asyncio.sleep(DELAY)
                await guest.join(number)
                await room.verify()
                for side, v in views.items():
                    v.log(
                        direction="seat",
                        room_creator=creator,
                        verified_peer=True,
                        room_digest=digest(online._words(number)),
                        role=1 if side == creator else 2,
                        mode=1,
                        matching=2,
                        rules=0,
                        step=1,
                    )
                    v.ready = True
                await asyncio.sleep(DELAY)
                room.check_connections()
                await guest._request("private room ready", online._ENTER_EXIT, online._words(3, 0))
                await views[creator].wait({45142}, timeout=6)
                for role, s in enumerate((host, guest), 1):
                    actual = await s.seat()
                    views[creator if role == 1 else visitor].log(
                        direction="ready", step=actual.step
                    )
                    check(
                        actual == online.Seat(s.peer, number, role, 0, 1, 2, 2),
                        f"unexpected ready state (step {actual.step})",
                    )
                await asyncio.sleep(DELAY)
                room.check_connections()
                await views[creator].submit(2401, guest.uid, 2)
                try:
                    yield views
                except (ValueError, online.RoomError) as exc:
                    pilot.write(out / "interrupted.json", {"at": pilot.now(), "reason": str(exc)})
                    # A live fight locks the team. Let the server finish before restoring.
                    if any(v.started and not v.ended for v in views.values()):
                        for _ in range(60):
                            if all(v.ended for v in views.values()) or any(
                                v.session.problem for v in views.values()
                            ):
                                break
                            await asyncio.sleep(0.5)
                    raise
            finally:
                for view in views.values():
                    view.exiting = True


def compare(data, parser, *args):
    values = [parser(data[side], *args) for side in SIDES]
    if parser in (events.replacement, events.settlement):
        # Each seat receives private PP. Never fill an opponent's hidden field with zero.
        rows = [v if isinstance(v, list) else [v] for v in values]
        merged = []
        for a, b in zip(*rows, strict=True):
            public = (
                "side",
                "slot",
                "pet_id",
                "skill_id",
                "atk_times",
                "hp",
                "max_hp",
                "hurt",
                "real_hurt",
                "crit",
                "gain_raw",
                "stages",
                "statuses",
            )
            check(
                all(a.get(k) == b.get(k) for k in public),
                f"{parser.__name__} public observations disagree",
            )
            merged.append(a if a["side"] == "player" else b)
        return merged if parser is events.settlement else merged[0]
    check(values[0] == values[1], f"{parser.__name__} observations disagree")
    return values[0]


FINISH = {
    12: (10009, 10008, 10001),
    32: (10001, 10005),
    3: (10003, 10001, 10002),
    4950: (38567, 38568),
    4951: (38572, 38571, 38570),
    4697: (37685, 37684, 37683),
    4439: (36235, 36236),
    4872: (38275, 38274, 29269, 29270),
    4685: (10054, 10018, 37615),
    4853: (38173, 38171, 29215, 29216),
    3432: (38553, 38551, 29465),
}


async def play(views, teams, cards, out, report, *, extension=False):
    owners = {v.session.uid: side for side, v in views.items()}

    async def act(side, cmd, *params, **kw):
        await asyncio.sleep(DELAY)
        for v in views.values():
            v.guard()
            check(not v.ended, "unexpected battle end")
        await views[side].submit(cmd, *params, **kw)

    _, data = await events.wait_pair(views, 2503)
    roster = {s: events.roster(data[s], owners, teams, s) for s in SIDES}
    pilot.write(out / "roster.json", roster)
    for side in SIDES:
        await act(side, 2404)
    _, data = await events.wait_pair(views, 2504)
    screens = {s: events.opening(data[s], owners, teams) for s in SIDES}
    opening = {s: screens[s][s] for s in SIDES}
    for screen in screens.values():
        check(all(screen[s]["hp"] == opening[s]["hp"] for s in SIDES), "different starting HP")
    pilot.write(out / "opening.json", opening)
    report("opened", hp=[opening[s]["hp"] for s in SIDES])
    active = {s: 0 for s in SIDES}
    rounds = []
    pp = {s: roster[s]["sides"][s][0]["pp"].copy() for s in SIDES}
    delayed = {}
    fainted = {s: set() for s in SIDES}
    window = len(cards["player"]["script"])
    check(window == len(cards["enemy"]["script"]) and (extension or window == 2), "window size")
    observation = window
    for n in range(1, 81):
        switches = {}
        used = False
        for side in SIDES:
            if n <= observation:
                choice = cards[side]["script"][n - 1]["choice"]
                if extension and choice.get("action_type") == "item":
                    previous = next(r for r in rounds[-1]["blocks"] if r["side"] == side)
                    check(
                        side == "player"
                        and n == 2
                        and choice["item_id"] == 300079
                        and active[side] == 0
                        and 0 < previous["hp"] < previous["max_hp"]
                        and teams[side].target[0]["id"] == 32,
                        "missing I0 condition",
                    )
                    await act(side, 2406, teams[side].keys[0], 300079, 0, turn=n)
                    used = True
                    continue
                if extension and choice.get("action_type") == "switch":
                    slot = choice["slot"] - 1
                    check(
                        slot == 1 - active[side]
                        and slot not in fainted[side]
                        and teams[side].target[slot]["id"] == choice["to_pet_id"],
                        "invalid voluntary switch",
                    )
                    switches[side] = slot
                    await act(side, 2407, teams[side].keys[slot], turn=n, slot=slot + 1)
                    continue
                skill = choice["skill_id"]
            else:
                options = FINISH[teams[side].target[active[side]]["id"]]
                if n == 2 and teams["enemy"].target[0]["id"] == 4950 and fainted["player"]:
                    options = (10001,) if side == "player" else (38567,)
                skill = next((k for k in options if pp[side].get(str(k), 0)), None)
                if (
                    extension
                    and active[side] == 0
                    and teams[side].target[0]["id"] == 4872
                    and skill in (29270, None)
                    and 1 not in fainted[side]
                ):
                    switches[side] = 1
                    await act(side, 2407, teams[side].keys[1], turn=n, slot=2)
                    continue
            check(skill and pp[side].get(str(skill), 0) > 0, "no available move")
            await act(side, 2405, skill, turn=n)
        # The opponent sees a replacement only after committing the next turn.
        for observer, (own_record, slot) in delayed.items():
            _, raw = await views[observer].wait({2407})
            compare({observer: raw, **own_record}, events.replacement, owners, teams, slot)
        delayed.clear()
        if used:
            _, raw = await events.wait_pair(views, 2406)
            pilot.write(out / f"item-{n:02}.json", compare(raw, events.item, owners))
        for side, slot in switches.items():
            _, raw = await events.wait_pair(views, 2407)
            changed = compare(raw, events.replacement, owners, teams, slot)
            check(changed["side"] == side, "wrong voluntary switch")
            active[side] = slot
            pp[side] = changed.get("pp") or roster[side]["sides"][side][slot]["pp"]
            pilot.write(out / f"switch-{n:02}-{side}.json", changed)
        cmd, data = await events.wait_pair(views, 2505, 2506, timeout=25)
        if cmd == 2506:
            break
        rows = compare(data, events.settlement, owners, teams, active, n)
        selected = {side: views[side].submitted[-1] for side in SIDES}
        entry = {"turn": n, "window": n <= observation, "submitted": selected, "blocks": rows}
        rounds.append(entry)
        pilot.write(out / f"turn-{n:02}.json", entry)
        report("settled", turn=n, blocks=[(r["side"], r["skill_id"], r["hp"]) for r in rows])
        for r in rows:
            side = r["side"]
            if r["hp"]:
                check(r.get("pp"), "missing own PP reading")
                pp[side] = r["pp"].copy()
            if n <= window:
                check(
                    sum(c == 2405 for c, _ in views[side].received)
                    == sum(isinstance(a, int) for a in views[side].submitted),
                    "missing skill acceptance",
                )
        # Zero-cap blocks have no PP. They are only a prompt to request the
        # single bench pet once. Neither a KO nor a change follows from that field alone.
        check(
            all(r["max_hp"] or ((extension or n > 2) and "pp" not in r) for r in rows),
            "uncertain HP",
        )

        dead = [r["side"] for r in rows if r["hp"] == 0]
        if extension and dead and n < observation:
            observation = n
            report("window_truncated", after_turn=n, sides=dead)
        for side in dead:
            fainted[side].add(active[side])
        if any(len(fainted[side]) == 2 for side in dead) or any(v.ended for v in views.values()):
            _, data = await events.wait_pair(views, 2506)
            break
        if dead:
            await asyncio.sleep(0.6)
            for side in dead:
                if not any(v.ended for v in views.values()):
                    await act(side, 2407, teams[side].keys[1 - active[side]])
            if any(v.ended for v in views.values()):
                _, data = await events.wait_pair(views, 2506)
                break
            for index, who in enumerate(dead):
                _, raw = await views[who].wait({2407})
                slot = 1 - active[who]
                changed = events.replacement(raw, owners, teams, slot)
                check(changed["side"] == who, "unexpected forced change")
                observer = next(s for s in SIDES if s != who)
                delayed[observer] = ({who: raw}, slot)
                active[who] = slot
                pp[who] = changed.get("pp") or roster[who]["sides"][who][slot]["pp"]
                pilot.write(out / f"replacement-{n:02}-{index}.json", changed)
                report("changed", side=who, slot=slot + 1, after_turn=n)
    else:
        raise ValueError("unexpected battle duration")
    end = compare(data, events.ending, owners)
    end["settlements"] = len(rounds)
    pilot.write(out / "end.json", end)
    report("ended", **end)
    if extension:
        check(len(rounds) >= 1, "no completed turn")
        return end
    check(len(rounds) >= 2, "incomplete window")
    for row in rounds[:2]:
        for block in row["blocks"]:
            check(
                block["slot"] == 1 and block["skill_id"] == row["submitted"][block["side"]],
                "opening skill not confirmed",
            )
    return end
