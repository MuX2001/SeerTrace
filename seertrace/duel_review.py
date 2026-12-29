"""Rebuild real P0/P1 observation windows from each seat's local journal, offline."""

import argparse
import base64
import itertools
import os
from datetime import datetime
from pathlib import Path

from . import duel_events as events
from . import duel_match, duel_team, trials, unity
from .model import SIDES
from .resource_audit import table, write
from .storage import check, decode, digest, encode, lines


def journal(path, perspective):
    raw = path.read_bytes()
    rows = []
    for _, row in lines(raw):
        check(row["side"] == perspective, "wrong session log")
        if row["direction"] == "receive" and row["cmd"] in events.BODIES:
            body = base64.b64decode(row["body"], validate=True)
            check(
                row["result"] == 0 and row["bytes"] == len(body) and digest(body) == row["sha256"],
                "unverified event",
            )
            row["body"] = body
        if rows:
            check(row["clock_ns"] >= rows[-1]["clock_ns"], "journal out of order")
        rows.append(row)
    return rows, digest(raw)


def participant_map(data, teams):
    src = unity.Reader(data)
    _, _, _, pets = unity._roster(src, sizes=(2,))
    src.done()
    owners = {}
    for (uid, key), row in pets.items():
        if row["slot"] == 1:
            matching = [
                s
                for s in SIDES
                if teams[s].keys[0] == key and teams[s].target[0]["id"] == row["pet_id"]
            ]
            check(len(matching) == 1, "unknown lead")
            owners[uid] = matching[0]
    check(set(owners.values()) == set(SIDES), "missing participant")
    return owners


def stages(data, owners, teams, n):
    src = unity.Reader(data)
    turn, count = src.words(2)
    check(turn == n and 1 <= count <= 14, "wrong phase round")
    result = []
    for _ in range(count):
        phase = src.word()
        pair = []
        for _ in range(2):
            uid, key, value = unity._phase(src)
            side = owners[uid]
            check(teams[side].keys[0] == key, "non-starter in window")
            pair.append({"side": side, "stages": value.get("stages", {})})
        check(pair[0]["side"] != pair[1]["side"], "missing phase side")
        result.append((phase, pair))
    src.done()
    return result


def read_window(rows):
    """Bind each own send and the subsequent acceptance to a fresh settlement."""
    active = False
    turns = []
    submission = accepted = stage = None
    for row in rows:
        cmd = row.get("cmd")
        if cmd == 2504:
            check(not active, "duplicate opening")
            active = True
        elif active and cmd == 2405:
            if row["direction"] == "submitted":
                check(
                    submission is None and row["turn"] == len(turns) + 1,
                    "duplicate or stale selection",
                )
                submission = row
            else:
                check(submission and accepted is None and row["bytes"] == 0, "unpaired acceptance")
                accepted = row
        elif active and cmd == 2595 and submission:
            check(not stage, "duplicate stage observation")
            stage = row["body"]
        elif active and cmd == 2505:
            check(submission and accepted and stage, "incomplete observation")
            turns.append((submission["skill_id"], stage, row["body"]))
            if len(turns) == 2:
                return turns
            submission = accepted = stage = None
        elif active and cmd in (2506, 2407):
            raise ValueError("interrupted observation window")
    raise ValueError("incomplete observation window")


def linked_history(path, ending, settlements, *, prior=None):
    if ending is None:
        return None
    if prior is None:
        prior = sorted(p for p in path.parent.glob("0?-P?-?") if p.name < path.name)
    linked = []
    for side in SIDES:
        before = prior[-1] / f"{side}.after.json" if prior else path.parent / f"{side}.before.json"
        after = path / f"{side}.after.json"
        if not (before.is_file() and after.is_file()):
            return None
        old = {r["key"] for r in decode(before.read_bytes())["pair"]}
        delta = [r for r in decode(after.read_bytes())["pair"] if r["key"] and r["key"] not in old]
        if len(delta) != 1:
            return None
        row = delta[0]
        check(row["turns"] == settlements and row["mode"] == 6, "history count or mode mismatch")
        check(
            ending["winner"] is None
            or row["result"] == ("self" if ending["winner"] == side else "peer"),
            "history outcome mismatch",
        )
        linked.append({k: row[k] for k in ("key", "finish", "turns", "mode")})
    check(linked[0] == linked[1], "history views disagree")
    return linked[0]


def review_match(path, teams):
    i, group, n = path.name.split("-")
    i, n = int(i), int(n)
    check(1 <= i <= 8 and duel_team.ORDER[i - 1] == (group, n), "wrong schedule")
    creator = SIDES[(n - 1) % 2]
    plan = (path.parent / f"{group}.json").read_bytes()
    views = {}
    sources = {"plan": digest(plan)}
    version = decode(plan)["client_version"]
    if version == duel_team.PILOT_VERSION:
        _, sources["reserve"] = duel_team.checked_reserve(path, {s: () for s in SIDES})
    else:
        check(version == "seertrace.duel/v1", "unknown pilot version")
    for side in SIDES:
        expected = list(trials.schedule(plan, side))[n - 1]
        check(decode((path / f"{side}.card.json").read_bytes()) == expected, "changed card")
        rows, sources[side] = journal(path / f"{side}.jsonl", side)
        check(
            rows[0]["direction"] == "seat"
            and rows[0]["verified_peer"]
            and rows[0]["room_creator"] == creator
            and rows[0]["role"] == 1 + int(side != creator)
            and (rows[0]["mode"], rows[0]["matching"], rows[0]["rules"]) == (1, 2, 0),
            "wrong room",
        )
        views[side] = rows
    check(len({v[0]["room_digest"] for v in views.values()}) == 1, "different rooms")

    def received(cmd):
        return {
            s: [r["body"] for r in v if r.get("cmd") == cmd and r["direction"] == "receive"]
            for s, v in views.items()
        }

    def one(cmd):
        inputs = received(cmd)
        check(all(len(x) == 1 for x in inputs.values()), "missing or duplicate event")
        return {s: b[0] for s, b in inputs.items()}

    ready = one(2503)
    owners = participant_map(ready["player"], teams)
    rosters = {s: events.roster(b, owners, teams, s)["sides"][s] for s, b in ready.items()}
    opening = {s: events.opening(b, owners, teams) for s, b in one(2504).items()}
    pp = {s: r[0]["pp"] for s, r in rosters.items()}
    hp = {s: r[0]["hp"] for s, r in rosters.items()}
    check(all(all(v[s]["hp"] == hp[s] for s in SIDES) for v in opening.values()), "incorrect HP")
    windows = {s: read_window(v) for s, v in views.items()}
    window = []
    for turn in (1, 2):
        actions, phases, blocks = (
            {s: w[turn - 1][j] for s, w in windows.items()} for j in range(3)
        )
        phase = duel_match.compare(phases, stages, owners, teams, turn)
        settlement = duel_match.compare(
            blocks, events.settlement, owners, teams, dict.fromkeys(SIDES, 0), turn
        )

        def read(phase_code, phase=phase):
            (pair,) = [pair for code, pair in phase if code == phase_code]
            return next(r["stages"].get("def") for r in pair if r["side"] == "player")

        sides = [r["side"] for r in settlement]
        check(
            [pair[0]["side"] for code, pair in phase if code in (101, 201)] == sides,
            "phase and block orders differ",
        )
        row = {
            "game": i,
            "group": group,
            "trial": n,
            "creator": creator,
            "turn": turn,
            "first_block": sides[0],
        }
        for r in settlement:
            side = r["side"]
            skill = actions[side]
            expected = 20001 if group == "P1" and side == "player" and turn == 1 else 10001
            check(
                skill == expected == r["skill_id"] and r["max_hp"] > 0,
                "script or resource mismatch",
            )
            before = pp[side]
            remaining = before.copy()
            remaining[str(skill)] -= 1
            check(remaining == r["pp"], "PP mismatch")
            row.update(
                {
                    f"{side}_{key}": val
                    for key, val in {
                        "submitted": skill,
                        "block": r["skill_id"],
                        "pp_before": before[str(skill)],
                        "pp_after": remaining[str(skill)],
                        "hp_before": hp[side],
                        "hp_after": r["hp"],
                        "count": r["atk_times"],
                        "crit": r["crit"],
                        "hurt": r["hurt"],
                        "real_hurt": r["real_hurt"],
                        "gain_raw": r["gain_raw"],
                    }.items()
                }
            )
            hp[side], pp[side] = r["hp"], remaining
        for code in (101, 102, 104, 201, 204, 1002):
            row[f"def_A_{code}"] = read(code)
        window.append(row)
    sent = sorted(r["clock_ns"] for v in views.values() for r in v if r["direction"] == "submitted")
    delay = min(b - a for a, b in itertools.pairwise(sent)) / 1e6
    end = None
    if any(received(2506).values()):
        end = duel_match.compare(one(2506), events.ending, owners)
    totals = [len(v) for v in received(2505).values()]
    check(totals[0] == totals[1], "unpaired settlements")
    return {
        "game": i,
        "history": linked_history(path, end, totals[0]),
        "folder": path.parent.name,
        "match": path.name,
        "sources": sources,
        "room": views["player"][0]["room_digest"],
        "window": window,
        "ending": end,
        "settlements": totals,
        "min_spacing_ms": round(delay, 3),
    }


def review(paths, teams, output):
    matches = sorted((review_match(p, teams) for p in paths), key=lambda m: m["game"])
    check(matches and len({m["game"] for m in matches}) == len(matches), "duplicate or empty pilot")
    check(
        len({m["sources"][s] for m in matches for s in SIDES}) == 2 * len(matches),
        "duplicate source",
    )
    keys = [m["history"]["key"] for m in matches if m["history"]]
    check(len(set(keys)) == len(keys), "reused history record")
    turns = [r for m in matches for r in m["window"]]
    groups = {}
    for group in ("P0", "P1"):
        subset = [r for r in turns if r["turn"] == 1 and r["group"] == group]
        groups[group] = {
            "openings": len(subset),
            "creators": sorted({r["creator"] for r in subset}),
            "critical_B": [r["game"] for r in subset if r["enemy_crit"]],
            "positive_noncritical_B_hurt": [
                r["enemy_hurt"]
                for r in subset
                if r["enemy_count"] == 1 and not r["enemy_crit"] and r["enemy_hurt"] > 0
            ],
            "def_plus_one_at_102": [r["game"] for r in subset if r["def_A_102"] == 1],
        }
    counts = {
        "windows": len(matches),
        "paired_history": len(keys),
        "all_turns": sum(m["settlements"][0] for m in matches),
        "turns": len(turns),
        "accepted_skills": 2 * len(turns),
        "first_player": sum(r["first_block"] == "player" for r in turns),
        "paired_endings": sum(m["ending"] is not None for m in matches),
        "min_spacing_ms": min(m["min_spacing_ms"] for m in matches),
    }
    output.mkdir(mode=0o700, exist_ok=False)
    write(
        output / "summary.json",
        {
            "schema": "seertrace.duel-review/v1",
            "origin": "private_live",
            "counts": counts,
            "groups": groups,
            "matches": matches,
        },
    )
    table(output / "windows.csv", list(turns[0]), (list(r.values()) for r in turns))
    return dict(output=str(output), **counts, groups=groups)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("audit", type=Path)
    cli.add_argument("handoff", type=Path)
    cli.add_argument("matches", type=Path, nargs="+", help="individual NN-Px-n directories")
    workspace = Path.home() / "workspace"
    cli.add_argument("--journals", type=Path, default=workspace / "data/seer-trace/inventories")
    args = cli.parse_args()
    os.umask(0o077)
    _, teams = duel_team.series(args.audit, args.handoff, args.journals)
    output = (
        workspace / "runs/seer-trace" / datetime.now().strftime("%Y-%m-%d_%H%M%S_%f_duel_review")
    )
    print(encode(review(args.matches, teams, output)))


if __name__ == "__main__":
    main()
