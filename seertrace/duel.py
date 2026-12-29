"""Run P0/P1 only on the two configured participants in numbered free rooms."""

import argparse
import asyncio
import fcntl
import os
import signal
import sys
from contextlib import AsyncExitStack
from datetime import datetime
from pathlib import Path

from . import (
    accounts,
    duel_match,
    duel_review,
    duel_team,
    exports,
    online,
    pilot,
    resources,
    trials,
)
from .model import SIDES
from .storage import check, encode

WORKSPACE = Path.home() / "workspace"
RUNS = WORKSPACE / "runs/seer-trace"


def report(event, **fields):
    print(encode(dict(event=event, at=pilot.now(), **fields)), flush=True)


def pair_rows(raw, uid, peer):
    """Retain the exact history rows belonging to this pair only."""
    rows = exports.read_history(raw)
    offsets = [r["offset"] for r in rows] + [len(raw)]
    selected = [
        raw[offsets[i] : offsets[i + 1]]
        for i, r in enumerate(rows)
        if r["me"] == uid and r["foe"] == peer
    ]
    return online._words(len(selected)) + b"".join(selected)


async def restore(manager, side, root):
    try:
        s = manager.session
        check(not (await s.seat()).number, "still seated, cannot restore")
        await manager.arrange(restore=True)
        raw = await duel_team.read(s, 43706)
        pilot.write(root / f"{s.alias}.restored.bag", raw)
        check(resources.bags(raw) == manager.original, "restoration not confirmed")
        report(
            "restored",
            side=side,
            byte_identical=raw == (root / f"{s.alias}.original.bag").read_bytes(),
        )
    except BaseException:
        report("restore_incomplete", side=side)
        raise


def freeze(plans, root, server):
    cards = {}
    for key, plan in plans.items():
        plan["client_version"] = duel_team.PILOT_VERSION
        plan["experiment"] = root.name + "-" + key
        plan["rules"] = [
            f"CN {server}. Two active pets per side, numbered traditional room, default rules.",
            "Empty reserve bags on both sides.",
            "Keep the audited equipment. Client version names the headless runner.",
            "Collect T1 and T2. Then attack to completion. Replace a fainted starter with slot 2.",
        ]
        raw = pilot.write(root / f"{key}.json", plan)
        cards[key] = {s: list(trials.schedule(raw, s)) for s in SIDES}
    return cards


async def execute(args, plans, teams, root, sessions, original, server):
    lineups = {s: duel_team.Lineup(sessions[s], teams[s], original[s], root) for s in SIDES}
    cards = freeze(plans, root, server)
    async with AsyncExitStack() as stack:
        for side, lineup in lineups.items():
            stack.push_async_callback(restore, lineup, side, root)
            await lineup.arrange()
            report("lineup_verified", side=side)
        for i in range(args.start, args.through + 1):
            group, n = duel_team.ORDER[i - 1]
            out = root / f"{i:02}-{group}-{n}"
            out.mkdir(mode=0o700)
            actions = {s: cards[group][s][n - 1] for s in SIDES}
            for side, a in actions.items():
                await lineups[side].ensure_full()
                pilot.write(out / f"{side}.card.json", a)
            await duel_team.record_reserve(root, i, lineups, teams)
            creator = actions["player"]["room_creator"]
            report("pairing", game=i, group=group, trial=n, creator=creator)
            async with duel_match.paired(sessions, creator, out) as views:
                await duel_match.play(views, teams, actions, out, report)
            await asyncio.sleep(1.5)
            for side, s in sessions.items():
                raw = await s.history()
                listing = pilot.history(raw, s.uid, s.peer)
                if i == args.through:
                    pilot.write(root / f"{side}.pair", pair_rows(raw, s.uid, s.peer))
                pilot.write(out / f"{side}.after.json", listing)
                report("history", side=side, pair=len(listing["pair"]))
        report("series_complete", first=args.start, last=args.through)


async def run(args, plans, teams, root):
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, asyncio.current_task().cancel)
    records, _ = accounts.inventory(args.env_file)
    label = ":".join(teams[s].alias for s in SIDES)
    (pair,) = accounts.select(records, [label])
    server = await online.game_server()
    async with AsyncExitStack() as stack:
        sessions, original = {}, {}
        for side, user, peer in zip(
            SIDES, (pair.host, pair.guest), (pair.guest, pair.host), strict=True
        ):
            session = await stack.enter_async_context(online.connect(user, peer, server))
            sessions[side] = session
            if args.restore_from or args.continue_from:
                check(not (await session.seat()).number, "account already in a room")
                filename = f"{user.alias}.original.bag"
                raw = ((args.restore_from or args.continue_from) / filename).read_bytes()
                before = resources.bags(raw)
                check(before == teams[side].original, "backup differs from the audited team")
                pilot.write(root / filename, raw)
                lineup = duel_team.Lineup(session, teams[side], before, root)
                current = await lineup.managed()
                report(
                    "current",
                    side=side,
                    active=[p["id"] for p in current["active"]],
                    reserve=[p["id"] for p in current["reserve"]],
                )
                if args.restore_from:
                    await restore(lineup, side, root)
                    continue
                check(duel_team.slots(current) == teams[side].keys, "expected exact pilot pair")
                await duel_team.profile(session, teams[side])
                original[side] = before
            else:
                current = await duel_team.inspect(session, teams[side], root)
                original[side] = current
            listing = await pilot.listing(session)
            pilot.write(root / f"{side}.before.json", listing)
            report(
                "verified",
                side=side,
                active=len(current["active"]),
                reserve=len(current["reserve"]),
                prior_pair=len(listing["pair"]),
            )
        if args.execute:
            await execute(args, plans, teams, root, sessions, original, server[0])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("audit", type=Path)
    cli.add_argument("handoff", type=Path)
    cli.add_argument("--journals", type=Path, default=WORKSPACE / "data/seer-trace/inventories")
    cli.add_argument("--env-file", type=Path, default=Path(".env"))
    cli.add_argument("--start", type=int, default=1, choices=range(1, 9))
    cli.add_argument("--through", type=int, default=8, choices=range(1, 9))
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="read-only online preflight")
    mode.add_argument("--execute", action="store_true", help="temporarily change teams and play")
    mode.add_argument(
        "--restore-from", type=Path, help="restore audited teams from one interrupted run"
    )
    cli.add_argument(
        "--continue-from",
        type=Path,
        help="use the saved backup if both exact pilot pairs are still active",
    )
    args = cli.parse_args()
    os.umask(0o077)
    try:
        check(not args.continue_from or args.execute, "--continue-from requires --execute")
        check(args.start <= args.through, "invalid pilot range")
        plans, teams = duel_team.series(args.audit, args.handoff, args.journals)
        report(
            "schedule",
            order=duel_team.ORDER,
            reserve={s: t.reserve for s, t in teams.items()},
            delay_ms=int(duel_team.DELAY * 1000),
        )
        if not (args.check or args.execute or args.restore_from):
            return 0
        RUNS.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (RUNS / ".duel.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")
            root = RUNS / (
                stamp
                + (
                    "_duel_restore"
                    if args.restore_from
                    else "_duel"
                    if args.execute
                    else "_duel_check"
                )
            )
            root.mkdir(mode=0o700)
            report("output", directory=str(root))
            asyncio.run(run(args, plans, teams, root))
        report("disconnected")
        if args.execute:
            summary = duel_review.review(
                sorted(root.glob("0?-P?-?")), teams, RUNS / f"{stamp}_duel_review"
            )
            check(
                summary["windows"] == summary["paired_endings"] == args.through - args.start + 1,
                "pilot did not complete the selected range",
            )
            report("reviewed", **summary)
        return 0
    except (online.RoomError, ValueError) as exc:
        report("stopped", reason=str(exc))
    except (KeyboardInterrupt, asyncio.CancelledError):
        report("interrupted")
        return 130
    except Exception as exc:  # noqa: BLE001 - sanitize any provider exception
        report("stopped", reason=type(exc).__name__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
