"""Build a local, read-only handoff from the confirmed pilot and the new paired replays."""

import argparse
import os
from collections import Counter, defaultdict
from datetime import datetime
from itertools import pairwise
from pathlib import Path

from . import (
    chenxi,
    duel_batch,
    duel_batch_review,
    duel_evidence,
    duel_replay,
    duel_speed,
    duel_team,
)
from .duel_batch_review import OBJECTS, load
from .model import SIDES
from .resource_audit import table, write
from .storage import check, digest, encode, lines


def trials(args):
    pilot = load(args.pilot / "summary.json")
    pair = max(args.pilot.parent / m["folder"] for m in pilot["matches"])
    duel_replay.verify(args.pilot, pair, OBJECTS)
    prior = load(args.pilot / "replay" / "verification.json")["comparisons"]
    source, initial = duel_team.series(args.audit, args.handoff, duel_batch.JOURNALS)
    for m in pilot["matches"]:
        folder = args.pilot.parent / m["folder"] / m["match"]
        group = m["match"].split("-")[1]
        (comparison,) = [row for row in prior if row["game"] == m["game"]]
        yield folder, initial, source[group], m | {"comparison": comparison}
    allowed = set(sum(duel_batch.BLOCKS.values(), ()))
    for root in args.runs:
        for t in initial.values():
            check(
                (root / f"{t.alias}.original.bag").read_bytes()
                == (root / f"{t.alias}.restored.bag").read_bytes(),
                "unconfirmed restoration",
            )
        results = duel_batch_review.review(root)
        order = [tuple(r) for r in load(root / "schedule.json")["order"]]
        check(set(order) <= allowed, "unknown experiment")
        _, plans, teams, _ = duel_batch.prepare(args.audit, args.handoff, order)
        if set(plans) <= duel_speed.GROUPS:
            check(
                load(root / "speed-start.json") == load(root / "speed-restored.json"),
                "speed setup not restored",
            )
            duel_speed.bind(root, plans, teams)
        for m in results:
            folder = root / m["match"]
            group, n = order[m["game"] - 1]
            check(folder.name.endswith(f"-{group}-{n}"), "schedule mismatch")
            frozen = load(root / (group + ".json"))
            check(
                frozen["sides"] == plans[group]["sides"]
                and frozen["client_version"] in ("seertrace.calibration/v1", duel_batch.VERSION),
                "unbound lineup",
            )
            yield folder, teams[group], plans[group], m


def csv_file(path, rows):
    header = list(dict.fromkeys(k for row in rows for k in row))
    table(path, header, ([r.get(k) for k in header] for r in rows))


def build(args, out):
    windows, ledger, sources, all_turns = [], [], [], []
    identities = set()
    references = set()
    counts = Counter()
    group_scores = defaultdict(Counter)
    replay_totals = Counter()
    stock = []
    for folder, teams, plan, match in trials(args):
        _, group, n = folder.name.split("-")
        check((group, n) not in identities, "duplicate trial")
        identities.add((group, n))
        check(match["history"]["key"] not in references, "duplicate match")
        references.add(match["history"]["key"])
        counts[group] += 1
        clocks = sorted(
            e["clock_ns"]
            for s in SIDES
            for _, e in lines((folder / f"{s}.jsonl").read_bytes())
            if e["direction"] == "submitted"
        )
        spacing = min(b - a for a, b in pairwise(clocks))
        comparison = match["comparison"]
        for field in ("parts", "rounds", "changes", "phases"):
            replay_totals[field] += comparison[field]
        if group == "I0":
            stock.append(load(folder.parent / (folder.name[:2] + ".stock.json")))
        cohort = {"P": "pilot", "H": "control", "Z": "validation"}.get(group[0], "order_switch")
        reserves = duel_evidence.reserve(folder)
        base = {"group": group, "trial": int(n), "host": SIDES[(int(n) - 1) % 2]}
        for s in SIDES:
            base[s + "_kinds"] = chenxi.peach(reserves[s]) // 15
        if group in duel_batch.CONTROL:
            check(
                tuple(base[s + "_kinds"] for s in SIDES) == duel_batch.CONTROL[group][1:],
                "wrong intervention",
            )
        rosters = load(folder / "roster.json")
        starting = {}
        for side in SIDES:
            seats = rosters[side]["sides"][side]
            lineup = plan["sides"][side]["team"]
            starting[side] = [
                {key: v[key] for key in ("pet_id", "slot", "level", "hp", "max_hp", "stats", "pp")}
                | {"soul": card["build"]["soul"], "skills": card["skills"]}
                for v, card in zip(seats, lineup, strict=True)
            ]
        first = next(lines((folder / "player.jsonl").read_bytes()))[1]
        sources.append(
            base
            | {
                "run": folder.parent.name,
                "match": folder.name,
                "seated_at": first["at"],
                "lineup": starting,
                "client": load(folder / "player.card.json")["client_version"],
                "sources": match["sources"],
                "reserve": reserves,
                "turns": match["settlements"][0],
                "replay": comparison,
                "min_spacing_ns": spacing,
            }
        )
        steps = len(plan["sides"]["player"]["script"])
        for t in duel_evidence.parse(folder, teams):
            i = t["turn"]
            if any(c["reason"] == "replacement" for c in t["changes"].values()):
                steps = min(steps, i - 1)
            prefix = base | {"turn": i}
            in_window = i <= steps or (group == "V1" and i == 2 and bool(t["changes"]))
            all_turns.append(prefix | {"window": in_window, **t})
            if in_window:
                for j, b in enumerate(t["blocks"], 1):
                    s = b["side"]
                    pressed = t["submitted"][s]
                    change = t["changes"].get(s, {})
                    first = teams[s].target[b["slot"] - 1]["skills"][0]["id"]
                    before = t["before"][s]
                    skill = str(b["skill_id"] or (pressed if isinstance(pressed, int) else first))
                    windows.append(
                        prefix
                        | {
                            "side": s,
                            "block": j,
                            "slot": b["slot"],
                            "pet": teams[s].target[b["slot"] - 1]["id"],
                            "first_skill": first,
                            "sent_skill": pressed if isinstance(pressed, int) else None,
                            "sent_switch": pressed.get("slot")
                            if isinstance(pressed, dict)
                            else None,
                            "sent_item": pressed.get("item_id")
                            if isinstance(pressed, dict)
                            else None,
                            **{
                                k: (t["item"] or {}).get(k) if s == "player" else None
                                for k in ("hp_raw", "delta_raw", "turn_raw")
                            },
                            "change": change.get("reason"),
                            "entry_hp": change.get("hp"),
                            "skill_id": b["skill_id"],
                            "count": b["atk_times"],
                            "priority": b["priority"],
                            "crit": b["crit"],
                            "hurt": b["hurt"],
                            "real_hurt": b["real_hurt"],
                            "gain_raw": b["gain_raw"],
                            "signs": encode(b["signs"]),
                            "statuses": encode(b["statuses"]),
                            "cap_before": before["max_hp"],
                            "pp_skill": skill,
                            "pp_before": before.get("pp", {}).get(skill),
                            "pp_after": b.get("pp", {}).get(skill),
                            "hp_start": before["hp"],
                            "hp_end": b["hp"] if b["max_hp"] else None,
                            "cap": b["max_hp"],
                            "status_22": next(
                                (v["turns"] for v in b["statuses"] if v["id"] == 22), 0
                            ),
                            **{
                                f"status_22_at_{p['code']}": next(
                                    (v["turns"] for v in p[s]["statuses"] if v["id"] == 22), 0
                                )
                                for p in t["phases"]
                                if p["turn"] == i and p["code"] in (102, 204, 1001)
                            },
                        }
                    )
            if group[0] in "PHOZ" or group in ("V0", "V2"):
                for r in duel_evidence.ledger(t, reserves):
                    ledger.append(prefix | r)
                    score = group_scores[cohort]
                    if r["observed"] is None:
                        score["unreadable"] += 1
                        continue
                    score["readable"] += 1
                    for variant in chenxi.VARIANTS:
                        value = r["prediction" if variant == "dynamic" else variant]
                        score[variant + "_miss"] += int(value != r["observed"])
    out.mkdir(mode=0o700)
    csv_file(out / "windows.csv", windows)
    csv_file(out / "hp.csv", ledger)
    with (out / "turns.jsonl").open("x", encoding="utf8") as stream:
        for row in all_turns:
            stream.write(encode(row) + "\n")
    result = {
        "schema": "seertrace.calibration-evidence/v1",
        "groups": counts,
        "matches": len(sources),
        "turns": len(all_turns),
        "replay": replay_totals,
        "min_spacing_ms": min(r["min_spacing_ns"] for r in sources) / 1e6,
        "stock": stock,
        "hp": dict(group_scores),
        "sources": sources,
        "files": {p.name: digest(p.read_bytes()) for p in sorted(out.iterdir())},
    }
    write(out / "summary.json", result)
    return {k: v for k, v in result.items() if k not in ("sources", "files")}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("audit", type=Path)
    cli.add_argument("handoff", type=Path)
    cli.add_argument("pilot", type=Path)
    cli.add_argument("runs", type=Path, nargs="+")
    args = cli.parse_args()
    os.umask(0o077)
    out = duel_batch.RUNS / (datetime.now().strftime("%Y-%m-%d_%H%M%S_%f") + "_duel_evidence")
    print(out)
    print(encode(build(args, out)))


if __name__ == "__main__":
    main()
