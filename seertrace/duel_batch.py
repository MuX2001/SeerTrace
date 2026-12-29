"""Bounded follow-ups to the two-account SeerJAX pilot. Offline unless explicitly started."""

import argparse
import asyncio
import fcntl
import os
import re
import signal
import stat
from contextlib import AsyncExitStack
from dataclasses import replace
from datetime import datetime
from functools import cache
from pathlib import Path

from . import (
    accounts,
    duel,
    duel_match,
    duel_speed,
    duel_team,
    online,
    pilot,
    probes,
    resources,
    trials,
)
from .duel import RUNS, WORKSPACE, report
from .duel_setup import Setup
from .model import SIDES
from .resource_rules import Rules
from .storage import check, decode, digest

PROFILE = WORKSPACE / "data/seer-trace/duel-profile.json"
VERSION = "seertrace.calibration/v2"
CONTROL = {
    "H1": ("P1", 1, 3),
    "H0": ("P1", 0, 3),
    "H4": ("P0", 0, 3),
    "H3": ("P0", 0, 0),
    "H2": ("P1", 2, 3),
}
FOLLOW_UP = {
    "Z0": ("P0", (10001, 20001) + (10001,) * 8),
    "Z1": ("O0", (10001, 10009, 10009)),
}
BLOCKS = {
    "order": (
        ("O0", 1),
        ("O1", 1),
        ("O1", 2),
        ("O0", 2),
        ("O1", 3),
        ("O0", 3),
        ("O0", 4),
        ("O1", 4),
    ),
    "switch": (
        ("V0", 1),
        ("V2", 1),
        ("V2", 2),
        ("V0", 2),
        ("V2", 3),
        ("V0", 3),
        ("V0", 4),
        ("V2", 4),
    ),
    "hp": tuple((g, n) for g in CONTROL for n in (1, 2)),
    "ko": tuple(("V1", n) for n in range(1, 5)),
    "item": tuple(("I0", n) for n in range(1, 5)),
    "validation": tuple((g, n) for g in FOLLOW_UP for n in range(1, 5)),
    "entry": tuple((g, n) for g in ("K3", "K4") for n in range(1, 5)),
    "manual": tuple((g, n) for g in ("K0", "K2") for n in range(1, 5)),
    "dual": tuple((g, n) for g in ("D0", "D2", "D1", "D3") for n in range(1, 5)),
    "wind": tuple((g, n) for g in ("W0", "W1") for n in range(1, 5)),
    "segments": tuple(("J2", n) for n in range(1, 5)),
    "priority": tuple((g, n) for g in ("J0", "J1") for n in range(1, 5)),
    "forms": tuple((g, n) for g in ("M0", "M1") for n in range(1, 5)),
    "durable": tuple((g, n) for g in ("X0", "X1") for n in range(1, 5)),
}
SUPPLEMENT = {"X0": "M0", "X1": "M1"}
REVERSED = {"W0", "W1", "J0", "J1", "J2", *SUPPLEMENT}
JOURNALS = WORKSPACE / "data/seer-trace/inventories"


def reserve_ids(group):
    """Only the HP interventions and the preregistered Z0 replication need reserves."""
    if group in CONTROL:
        _, a, b = CONTROL[group]
    elif group == "Z0":
        a, b = 2, 3
    else:
        a, b = 0, 0
    # Fixed species and slot order, independent of what happens to be in the bag.
    return {"player": (2512, 2520)[:a], "enemy": (2512, 2530, 2520)[:b]}


@cache
def profile():
    """Pin one owner-approved study per process, independently of the supplied handoff."""
    try:
        with PROFILE.open("rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError
            data = decode(stream.read())
        if not (
            isinstance(data, dict)
            and set(data) == {"manifest", "durable"}
            and re.fullmatch("[0-9a-f]{64}", data["manifest"])
            and isinstance(data["durable"], dict)
            and set(data["durable"]) == {"ALPHA", "BETA"}
            and all(re.fullmatch(f"{a}-[0-9]{{4}}", v) for a, v in data["durable"].items())
        ):
            raise ValueError
    except (OSError, TypeError, ValueError):
        raise ValueError("need a private duel-profile.json, see docs/duel-batch.md") from None
    return data


def durable(plan, group, rosters, scripts, instances):
    """Keep the M scripts, separately label a faster, durable opponent."""
    parent = SUPPLEMENT[group]
    plan.update(
        experiment=group,
        rules=[
            f"Supplement to {parent}. Different individuals and opponent. Never pool with M.",
            "Observe 29269 vs 20001 for up to five turns. Enemy has soul 1888.",
        ],
    )
    for side, alias in (("player", "BETA"), ("enemy", "ALPHA")):
        instance = instances[alias]
        check(instance in rosters[alias], "unknown supplemental individual")
        row = rosters[alias][instance]
        data = row["build"]
        (soul,) = row["souls"]
        card = plan["sides"][side]
        card["script"] = scripts[parent]["sides"][side]["script"]
        b = card["team"][1]["build"]["inventory"]
        inv = {
            "instance": instance,
            "location": row["location"],
            "panel": probes._panel(row),
            "current_hp": data["pvp_curHp"],
            "skills": data["skills"],
            "soul_candidates": soul["candidates"],
            "marks": data["marks"],
            "outfit": b["outfit"],
            "title": b["title"],
            "source_sha256": row["source"]["sha256"],
        }
        moves = [m["id"] for m in data["skills"]]
        if side == "player":
            moves = scripts[parent]["sides"][side]["team"][0]["skills"]
        mods = {k: data[k] for k in ("marks", "nature", "trait_candidates", "resistance")} | {
            "outfit": b["outfit"]
        }
        build = {
            "inventory": inv,
            "panel": inv["panel"],
            "modifiers": mods,
            "soul": soul["soul_id"],
            "pp": {str(m["id"]): m["pp"] for m in data["skills"]},
        }
        card["team"][0] = {
            "pet_id": row["species"],
            "level": row["level"],
            "skills": moves,
            "build": build,
        }
    probes._validate_draft(plan)


def prepare(audit, handoff, order):
    study = profile()
    raw = (handoff / "sha256.json").read_bytes()
    check(digest(raw) == study["manifest"], "unknown handoff")
    hashes = decode(raw)
    groups = decode(probes._checked(handoff, hashes, "queue.json"))["groups"]
    snapshots = {}
    _, initial = duel_team.series(audit, handoff, JOURNALS, snapshots=snapshots)
    directions = {g in REVERSED for g, _ in order}
    check(len(directions) == 1, "use a separate run when the two roles change")
    check(len({g in duel_speed.GROUPS for g, _ in order}) == 1, "separate the speed adjustment")
    if True in directions:
        initial = dict(zip(SIDES, reversed(initial.values()), strict=True))
        snapshots = dict(zip(SIDES, reversed(snapshots.values()), strict=True))
    plans, teams, extras = {}, {}, {s: {} for s in SIDES}
    if any(g in SUPPLEMENT for g, _ in order):
        _, rosters, _, scripts, _, _ = probes.inputs(audit, handoff, Rules())
    for group in dict.fromkeys(g for g, _ in order):
        parent = CONTROL[group][0] if group in CONTROL else group
        if group in SUPPLEMENT:
            parent = "J2"
        if group in FOLLOW_UP:
            parent = FOLLOW_UP[group][0]
        (spec,) = [x for x in groups if x["id"] == parent]
        plan = decode(probes._checked(handoff, hashes, spec["plan"]))
        probes._validate_draft(plan)
        check(
            plan["experiment"] == parent
            and plan["repetitions"] == 4
            and plan["first_host"] == "player"
            and plan["split"] == "development"
            and spec["roles"] == {s: t.alias for s, t in initial.items()},
            "unexpected plan",
        )
        if group in SUPPLEMENT:
            durable(plan, group, rosters, scripts, study["durable"])
        if group in CONTROL:
            _, a, b = CONTROL[group]
            plan.update(experiment=group, repetitions=2)
            plan["rules"] = [f"{parent} script. Reserve brothers A={a}, B={b}. Both wear 447."]
        if group in FOLLOW_UP:
            plan.update(experiment=group)
            plan["rules"] = [
                "Keep the same equipment. Use both submitted IDs and observed damage.",
                "Z0 both use defense on T2, then attack. Z1 checks the odd max HP threshold.",
            ]
            for card in plan["sides"].values():
                card["script"] = [
                    {"turn": n, "choice": {"action_type": "skill", "skill_id": skill}}
                    for n, skill in enumerate(FOLLOW_UP[group][1], 1)
                ]
        teams[group] = {}
        reserves = reserve_ids(group)
        for side, base in initial.items():
            snap = snapshots[side]
            duel_team.resolve_reserve(base.original["reserve"], reserves[side])
            target = []
            for card in plan["sides"][side]["team"]:
                build = card["build"]
                inv = build["inventory"]
                (key,) = [
                    k for k, v in snap["sources"].items() if v["sha256"] == inv["source_sha256"]
                ]
                p = snap["details"][key]
                moves = [m for m in p["skills"] if m["id"]]
                if key not in base.keys:
                    check(
                        (side, p["id"], build["soul"])
                        in {
                            ("enemy", 4950, 2149),
                            ("player", 4853, 2038),
                            ("enemy", 3432, 2150),
                            ("player", 4950, 2149),
                            ("player", 4951, 2151),
                            ("player", 4697, 1898),
                            ("enemy", 4439, None),
                            ("player", 4872, 2059),
                            ("enemy", 4685, 1888),
                        }
                        and inv["soul_candidates"] == ([build["soul"]] if build["soul"] else [])
                        and snap["locations"][key]["location"]
                        == inv["location"]
                        == ("storage" if p["id"] in Setup.STORED else "favorite"),
                        "unsupported location or soul",
                    )
                    extras[side][key] = p
                if group in ("M0", "M1", *SUPPLEMENT) and p["id"] == 4872:
                    check(
                        sorted(m["id"] for m in moves) == [29269, 29270, 38273, 38274, 38275]
                        and moves[-1]["id"] == 38275
                        and all(
                            snap["marks"][p[k]][5] == 0
                            for k in ("abilityMark", "skillMark", "commonMark")
                        ),
                        "unexpected skills or bound skill gem",
                    )
                    moves = [
                        {"id": 29267 if group.endswith("0") else 29268, "pp": 1},
                        *(m for m in sorted(moves, key=lambda m: m["id"]) if m["id"] != 38273),
                    ]
                    p = p | {"skills": moves}
                    build["panel"] = inv["panel"]
                    build["pp"] = {str(m["id"]): m["pp"] for m in moves}
                    if group not in SUPPLEMENT:
                        plan["rules"].append(
                            "Deviation: original speed A > B. Descriptive status series only."
                        )
                elif [m["id"] for m in moves] != card["skills"]:
                    check(
                        (group, p["id"]) in (("V1", 4950), ("K4", 4853), ("W0", 4951), ("W1", 4951))
                        and len(moves) == 5
                        and card["skills"][4] == moves[4]["id"]
                        and sorted(card["skills"]) == sorted(m["id"] for m in moves),
                        "unexpected move change",
                    )
                    moves = [{m["id"]: m for m in moves}[k] for k in card["skills"]]
                    p = p | {"skills": moves}
                    build["panel"] = inv["panel"]
                    build["pp"] = {str(m["id"]): m["pp"] for m in moves}
                check(
                    p["id"] == card["pet_id"]
                    and p["level"] == 100
                    and inv["instance"]
                    == f"{base.alias}-{sorted(snap['roster']).index(key) + 1:04d}"
                    and p["pvp_curHp"] == p["pvp_hp_total"] > 0
                    and probes._panel({"build": p}) == build["panel"]
                    and [m["id"] for m in moves] == card["skills"]
                    and {str(m["id"]): m["pp"] for m in moves} == build["pp"],
                    "unverified handoff individual",
                )
                target.append(p)
            teams[group][side] = replace(base, target=target, reserve=reserves[side])
        plans[group] = plan
    return initial, plans, teams, extras


def freeze(root, plans, server):
    cards = {}
    for group, plan in plans.items():
        reserves = reserve_ids(group)
        frozen = plan | {
            "client_version": VERSION,
            "experiment": root.name + "-" + group,
            "rules": [
                *plan["rules"],
                f"CN {server}. Traditional numbered room, two per side.",
                f"Exact reserves A={list(reserves['player'])}, B={list(reserves['enemy'])}.",
            ],
        }
        raw = pilot.write(root / f"{group}.json", frozen)
        cards[group] = {s: list(trials.schedule(raw, s)) for s in SIDES}
    return cards


async def match(sessions, teams, actions, out):
    out.mkdir(mode=0o700)
    for side, card in actions.items():
        pilot.write(out / f"{side}.card.json", card)
    creator = actions["player"]["room_creator"]
    report("pairing", match=out.name, creator=creator)
    async with duel_match.paired(sessions, creator, out) as views:
        await duel_match.play(views, teams, actions, out, report, extension=True)
    await asyncio.sleep(1.5)
    for side, s in sessions.items():
        raw = await s.history()
        pilot.write(out / f"{side}.pair", duel.pair_rows(raw, s.uid, s.peer))
        pilot.write(out / f"{side}.after.json", pilot.history(raw, s.uid, s.peer))


async def run(order, prepared, root, env_file, restore_from):
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, asyncio.current_task().cancel)
    initial, plans, teams, extras = prepared
    records, _ = accounts.inventory(env_file)
    (pair,) = accounts.select(records, [":".join(initial[s].alias for s in SIDES)])
    server = await online.game_server()
    sessions, managers = {}, {}
    async with AsyncExitStack() as stack:
        for side, user, peer in zip(
            SIDES, (pair.host, pair.guest), (pair.guest, pair.host), strict=True
        ):
            session = await stack.enter_async_context(online.connect(user, peer, server))
            sessions[side] = session
            base = initial[side]
            if restore_from:
                check(not (await session.seat()).number, "account already in a room")
                name = f"{base.alias}.original.bag"
                raw = pilot.write(root / name, (restore_from / name).read_bytes())
                bag = resources.bags(raw)
                check(bag == base.original, "wrong backup")
            else:
                bag = await duel_team.inspect(session, base, root)
                pilot.write(root / f"{side}.before.json", await pilot.listing(session))
            managers[side] = Setup(session, base, bag, root, extras[side])
            if not restore_from:
                await managers[side].preflight()
                if side == "player":
                    item = await duel_team.read(session, 42399, 1, 300079)
                    check(
                        item == bytes(4)
                        or (len(item) >= 12 and item[:8] == online._words(1, 300079)),
                        "invalid item listing",
                    )
                    count = resources.word(item, 8) if len(item) >= 12 else None
                    pilot.write(root / "item.json", {"item": 300079, "available": count})
                    if "I0" in plans:
                        check(
                            count and count >= sum(g == "I0" for g, _ in order),
                            "insufficient stock",
                        )
            report("verified", side=side)
        for side, manager in managers.items():
            stack.push_async_callback(manager.reset, side)
        speed = set(plans) <= duel_speed.GROUPS
        if speed:
            adjustment = duel_speed.Speed(managers["player"], teams[order[0][0]]["player"])
            stack.push_async_callback(adjustment.restore, restore_from or root)
            if restore_from and (restore_from / "speed-start.json").exists():
                pilot.write(
                    root / "speed-start.json", (restore_from / "speed-start.json").read_bytes()
                )
            if not restore_from:
                await adjustment.apply(plans, teams)
        cards = {} if restore_from else freeze(root, plans, server[0])
        for i, (group, n) in enumerate([] if restore_from else order, 1):
            for side, manager in managers.items():
                await manager.select(teams[group][side])
            await duel_team.record_reserve(root, i, managers, teams[group])
            actions = {s: cards[group][s][n - 1] for s in SIDES}
            await match(sessions, teams[group], actions, root / f"{i:02}-{group}-{n}")
            if group == "I0":
                raw = await duel_team.read(sessions["player"], 42399, 1, 300079)
                remaining = resources.word(raw, 8) if raw != bytes(4) else 0
                check(count - remaining in (0, 1), "unexpected item delta")
                pilot.write(root / f"{i:02}.stock.json", {"before": count, "after": remaining})
                count = remaining
        if not restore_from:
            report("completed", games=len(order))
    if speed and (root / "speed-start.json").exists():
        await asyncio.sleep(1.5)
        async with online.connect(pair.host, pair.guest, server) as session:
            await duel_team.profile(session, initial["player"])
            check(
                await duel_team.read(session, 43706) == (root / "BETA.original.bag").read_bytes(),
                "bag mismatch after reconnect",
            )
            pilot.write(root / "speed-restored.json", (root / "speed-start.json").read_bytes())
            report("equipment_restored", pet=4697)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("audit", type=Path)
    cli.add_argument("handoff", type=Path)
    cli.add_argument("blocks", nargs="+", choices=BLOCKS)
    cli.add_argument("--start", type=int, default=1)
    cli.add_argument("--through", type=int)
    cli.add_argument("--env-file", type=Path, default=Path(".env"))
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true")
    mode.add_argument("--restore-from", type=Path)
    args = cli.parse_args()
    os.umask(0o077)
    order = [row for block in args.blocks for row in BLOCKS[block]]
    stop = len(order) if args.through is None else args.through
    check(
        len(order) == len(set(order)) and 1 <= args.start <= stop <= len(order),
        "invalid block range",
    )
    order = order[args.start - 1 : stop]
    prepared = prepare(args.audit, args.handoff, order)
    report(
        "schedule",
        order=order,
        reserves={g: reserve_ids(g) for g in prepared[1]},
        delay_ms=int(duel_team.DELAY * 1000),
    )
    if not (args.execute or args.restore_from):
        return 0
    with (RUNS / ".duel.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        root = RUNS / (
            datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")
            + ("_calibration" if args.execute else "_calibration_restore")
        )
        root.mkdir(mode=0o700)
        report("output", directory=str(root))
        pilot.write(root / "schedule.json", {"order": order, "manifest": profile()["manifest"]})
        try:
            asyncio.run(run(order, prepared, root, args.env_file, args.restore_from))
        except (ValueError, online.RoomError) as exc:
            report("stopped", reason=str(exc))
            return 1
        except Exception as exc:  # noqa: BLE001 - keep live account errors private
            report("stopped", reason=type(exc).__name__)
            return 1
    report("disconnected")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
