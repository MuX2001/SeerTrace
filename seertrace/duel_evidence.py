"""Project paired journals into reproducible observation rows for the private handoff."""

from . import chenxi, duel_events, duel_match, duel_review, duel_team, resources, unity
from .duel_batch_review import load
from .model import SIDES
from .storage import check

# Name correspondence only. Leave raw status vectors untouched. The client uses
# AbstractEffectInfo.statusDict, Fight Lab uses simulator/statuses.mjs.
STATUSES = (
    (0, "麻痹", 5),
    (6, "害怕", 7),
    (7, "疲惫", 6),
    (20, "失明", 18),
    (21, "抵抗异常", None),
    (22, "焚烬", 20),
    (29, "失神", 15),
)


def phases(raw, owners):
    src = unity.Reader(raw)
    n, count = src.words(2)
    check(1 <= count <= 14, "unexpected phase count")
    for _ in range(count):
        phase = src.word()
        pair = {}
        for _ in range(2):
            uid, _, value = unity._phase(src)
            pair[owners[uid]] = value
        check(set(pair) == set(SIDES), "missing phase participant")
        yield {"turn": n, "code": phase, **pair}
    src.done()


def parse(folder, teams):
    logs = {s: duel_review.journal(folder / f"{s}.jsonl", s)[0] for s in SIDES}

    def received(cmd):
        return {
            s: [r["body"] for r in rows if r.get("cmd") == cmd and r["direction"] == "receive"]
            for s, rows in logs.items()
        }

    def one(cmd):
        data = received(cmd)
        check(all(len(rows) == 1 for rows in data.values()), "missing or duplicate battle event")
        return {s: rows[0] for s, rows in data.items()}

    rosters = one(2503)
    owners = duel_review.participant_map(rosters["player"], teams)
    roster = {s: duel_events.roster(raw, owners, teams, s) for s, raw in rosters.items()}
    check(roster == load(folder / "roster.json"), "roster mismatch")
    own = {s: roster[s]["sides"][s] for s in SIDES}
    for side, lineup in own.items():
        for pet, reference in zip(lineup, teams[side].target, strict=True):
            check(
                list(pet["pp"]) == [str(m["id"]) for m in reference["skills"] if m["id"]],
                "wrong skill order in live roster",
            )
    opening = {s: duel_events.opening(raw, owners, teams)[s] for s, raw in one(2504).items()}
    check(opening == load(folder / "opening.json"), "opening mismatch")
    active = {s: 0 for s in SIDES}
    end = duel_match.compare(one(2506), duel_events.ending, owners)
    side_turns = {}
    for side, log in logs.items():
        moves = []
        incoming, stages = [], []
        choice = None
        item = None
        acknowledged = False
        for r in log:
            cmd = r.get("cmd")
            if r["direction"] == "submitted":
                if r.get("turn"):
                    check(choice is None and r["turn"] == len(moves) + 1, "wrong turn")
                    choice = (
                        r["skill_id"]
                        if cmd == 2405
                        else {"item_id": r["item_id"]}
                        if cmd == 2406
                        else {"slot": r["slot"]}
                    )
            elif cmd == 2405:
                check(
                    isinstance(choice, int) and not acknowledged and not r["body"],
                    "unbound receipt",
                )
                acknowledged = True
            elif cmd == 2407 and r["body"]:
                incoming.append(r["body"])
            elif cmd == 2406 and r["body"]:
                check(item is None, "duplicate item reading")
                item = duel_events.item(r["body"], owners)
            elif cmd == 2595:
                stages.extend(phases(r["body"], owners))
            elif cmd == 2505:
                check(choice and (acknowledged or isinstance(choice, dict)), "unconfirmed choice")
                moves.append((choice, incoming, stages, r["body"], item))
                item = None
                incoming, stages = [], []
                choice = None
                acknowledged = False
        check(not choice and not incoming and item is None, "unfinished play")
        side_turns[side] = moves
    check(
        end | {"settlements": len(side_turns["player"])} == load(folder / "end.json"),
        "ending mismatch",
    )
    current = {s: own[s][0] | opening[s] for s in SIDES}
    for n, pair in enumerate(zip(*(side_turns[s] for s in SIDES), strict=True), 1):
        check(pair[0][2] == pair[1][2], "phase views disagree")
        selected = {s: q[0] for s, q in zip(SIDES, pair, strict=True)}
        item = pair[0][4]
        check(item == pair[1][4], "item views disagree")
        if item is not None:
            check(
                selected["player"] == {"item_id": item["item_id"]}
                and item == load(folder / f"item-{n:02}.json"),
                "item choice differs",
            )
        changes = {}
        for raw in zip(pair[0][1], pair[1][1], strict=True):
            who = owners[int.from_bytes(raw[0][:4], "big")]
            slot = 1 - active[who]
            data = dict(zip(SIDES, raw, strict=True))
            changed = duel_match.compare(data, duel_events.replacement, owners, teams, slot)
            check(changed["side"] == who and who not in changes, "unresolved change")
            elective = isinstance(selected[who], dict) and "slot" in selected[who]
            if elective:
                check(selected[who]["slot"] == slot + 1, "switch choice differs")
            changes[who] = changed | {
                "reason": "voluntary" if elective else "replacement",
                "slot": slot + 1,
            }
            current[who] = changed
            active[who] = slot
        check(
            all(
                isinstance(c, int) or s in changes or (item and "item_id" in c)
                for s, c in selected.items()
            ),
            "missing change",
        )
        data = {s: q[3] for s, q in zip(SIDES, pair, strict=True)}
        blocks = duel_match.compare(data, duel_events.settlement, owners, teams, active, n)
        live = load(folder / f"turn-{n:02}.json")
        check(
            live["turn"] == n and live["blocks"] == blocks and live["submitted"] == selected,
            "turn file differs from log",
        )
        yield {
            "turn": n,
            "submitted": selected,
            "changes": changes,
            "blocks": blocks,
            "before": current,
            "phases": pair[0][2],
            "item": item,
        }
        current = {b["side"]: b for b in blocks}


def reserve(folder):
    from . import duel_batch

    group = folder.name.split("-")[1]
    version = load(folder.parent / f"{group}.json")["client_version"]
    pilot = group in ("P0", "P1")
    if version == (duel_team.PILOT_VERSION if pilot else duel_batch.VERSION):
        return duel_team.checked_reserve(folder, duel_batch.reserve_ids(group))[0]

    # Only v1 kept the audited reserve by default. Early P/O/V runs have no
    # separate pre-match file, so their HP ledger still needs the original bags.
    legacy = "seertrace.duel/v1" if pilot else "seertrace.calibration/v1"
    check(version == legacy, "unknown reserve protocol")
    path = folder.parent / (folder.name[:2] + ".reserve.json")
    aliases = ("BETA", "ALPHA") if group in duel_batch.REVERSED else ("ALPHA", "BETA")
    original = {
        s: [
            p["id"]
            for p in resources.bags((folder.parent / f"{alias}.original.bag").read_bytes())[
                "reserve"
            ]
        ]
        for s, alias in zip(SIDES, aliases, strict=True)
    }
    if group.startswith("H"):
        check(path.is_file(), "missing reserve intervention")
        actual = load(path)
        for s in SIDES:
            check(
                [k for k in actual[s] if k not in chenxi.BROTHERS]
                == [k for k in original[s] if k not in chenxi.BROTHERS]
                and all(k in original[s] for k in actual[s]),
                "uncontrolled reserve change",
            )
        return actual
    if path.exists():
        check(load(path) == original, "unexpected reserve intervention")
    elif group.startswith("Z"):
        raise ValueError("missing validation reserve")
    return original


def ledger(turn, reserves):
    hp = {s: r["hp"] for s, r in turn["before"].items()}
    cap = {s: r["max_hp"] for s, r in turn["before"].items()}
    alternatives = {v: chenxi.settle(hp, cap, turn["blocks"], reserves, v) for v in chenxi.VARIANTS}
    for b in turn["blocks"]:
        s = b["side"]
        row = {
            "side": s,
            "observed": b["hp"] if b["max_hp"] else None,
            **alternatives["dynamic"][s],
        }
        for v in chenxi.VARIANTS[1:]:
            row[v] = alternatives[v][s]["prediction"]
        yield row
