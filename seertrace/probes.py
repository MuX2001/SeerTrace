"""Check a private handoff, draft extra controls and optionally rehearse offline."""

import argparse
import os
import re
import subprocess
from collections import Counter
from datetime import datetime
from pathlib import Path

from . import storage, trials
from .model import SIDES
from .resource_audit import table, write
from .resource_cases import plain_pets
from .resource_rules import LAB, Rules
from .storage import check, decode, digest, encode

# Reviewed Fight Lab 8b8b9b4. Only the standalone simulator is used.
ENGINE_HASH = "1eb69a298075cc055adbe96d4431c2ec2a9b6b9aa67ab3cd2db06791972893d9"
BASELINE = ("P0", "P1", "O0", "O1", "V0", "V2")
PANEL = ("hp", "attack", "defence", "s_a", "s_d", "speed")


def _checked(root, hashes, name):
    path = (root / name).resolve()
    check(path.is_relative_to(root.resolve()), "file outside input directory")
    data = path.read_bytes()
    check(digest(data) == hashes[name], f"changed input: {name}")
    return data


def _validate_draft(plan):
    # A real schedule must still fail until the client version is supplied.
    version = plan["client_version"]
    trials.plan(
        encode({**plan, "client_version": "offline" if version is None else version}).encode()
    )


def inputs(audit, handoff, rules):
    hashes = decode((audit / "digests.json").read_bytes())
    manifest = decode((handoff / "sha256.json").read_bytes())
    queue = decode(_checked(handoff, manifest, "queue.json"))
    summary = decode(_checked(audit, hashes, "summary.json"))
    check(queue["schema"] == "seerjax.private-handoff/v1", "unexpected handoff")
    check(summary["schema"] == "seertrace.resources/v1", "unexpected inventory audit")
    check(summary["references"] == rules.sources, "different public rules")
    accounts = summary["accounts"]
    aliases = [a["alias"] for a in accounts]
    check(len(aliases) == len(set(aliases)) == 2, "need two accounts")
    rosters = {}
    for a in accounts:
        alias = a["alias"]
        check(re.fullmatch("[A-Z][A-Z0-9_]{0,31}", alias), "invalid account alias")
        check(a["closed"] and a["count_matches"] and a["region"] == "CN", "incomplete CN audit")
        name = f"{alias}/pets.jsonl"
        raw = _checked(audit, hashes, name)
        check(digest(raw) == queue["inventory_sha256"][alias], "handoff uses different inventory")
        rows = {}
        for _, row in storage.lines(raw):
            key = row["instance"]
            check(
                row["schema"] == "seertrace.pet/v1" and row["alias"] == alias and key not in rows,
                "invalid or duplicate inventory entry",
            )
            rows[key] = row
        check(len(rows) == a["instances"] == a["counts"]["builds"], "incomplete inventory")
        rosters[alias] = rows

    plans, review = {}, []
    for group in queue["groups"]:
        key, roles = group["id"], group["roles"]
        check(
            key not in plans and set(roles) == set(SIDES) and set(roles.values()) == set(aliases),
            "duplicate or mixed group",
        )
        plan = decode(_checked(handoff, manifest, group["plan"]))
        _validate_draft(plan)
        check(plan["experiment"] == key and plan["repetitions"] == group["count"], "group mismatch")
        plans[key] = plan
        misplaced = []
        for side in SIDES:
            for slot, pet in enumerate(plan["sides"][side]["team"], 1):
                inv = pet["build"]["inventory"]
                r = rosters[roles[side]][inv["instance"]]
                check(
                    r["species"] == pet["pet_id"] and r["source"]["sha256"] == inv["source_sha256"],
                    "pet does not match snapshot",
                )
                if (r["location"], r.get("slot")) != ("active", slot):
                    misplaced.append(r["instance"])
        review.append(
            {
                "id": key,
                "count": group["count"],
                "needs_position": misplaced,
                "concerns": group["concerns"],
                "client_version": plan["client_version"],
            }
        )
    cases = decode(_checked(audit, hashes, "cases.json"))
    sources = {
        "inventory_sha256": queue["inventory_sha256"],
        "queue_sha256": manifest["queue.json"],
        "audit_sha256": hashes["summary.json"],
        "cases_sha256": hashes["cases.json"],
    }
    return accounts, rosters, cases, plans, review, sources


def _panel(row):
    values = [row["build"][f"pvp_{k}_total"] for k in PANEL]
    return dict(zip(("hp", "atk", "def", "sp_atk", "sp_def", "spd"), values, strict=True))


def _full(row, rules):
    slots = row["build"]["skills"]
    moves = [s for s in slots if s["id"]]
    return (
        len(slots) == 5
        and not slots[-1]["id"]
        and len({s["id"] for s in moves}) == 4
        and all(s["pp"] == rules.skill(s["id"]).get("max_pp") and s["pp"] > 0 for s in moves)
        and not set(_moves(row)).intersection(rules.pets[str(row["species"])]["fifth_skills"])
        and all(x > 0 for x in _panel(row).values())
    )


def _eligible(rows, rules):
    return {r["instance"]: r for r in plain_pets(rows, rules) if _full(r, rules)}


def _moves(row):
    return tuple(s["id"] for s in row["build"]["skills"] if s["id"])


def speed_pairs(left, right):
    """Same species and same slots. Bracket a middle speed by two ties."""

    def index(rows, species, move):
        by_speed = {}
        for r in sorted(rows, key=lambda r: r["instance"]):
            kit = _moves(r)
            if r["species"] == species and move in kit:
                by_speed.setdefault((kit, _panel(r)["spd"]), r)
        return by_speed

    a, b = (index(rows, 32, 20001) for rows in (left, right))
    for k in sorted(a.keys() & b.keys()):
        yield "S0", a[k], b[k], 20001
        break
    a, b = (index(rows, 12, 20002) for rows in (left, right))
    for low in sorted(a.keys() & b.keys()):
        kit, speed = low
        mid, high = (kit, speed + 1), (kit, speed + 2)
        if mid in a and high in a and high in b:
            yield "S1", a[low], b[low], 20002
            yield "S2", a[mid], b[low], 20002
            yield "S3", a[mid], b[high], 20002
            yield "S4", a[high], b[high], 20002
            break


def _draft(key, accounts, pair, moves, instruction):
    sides = {}
    for side, account, row, move in zip(SIDES, accounts, pair, moves, strict=True):
        check(move in _moves(row), "missing scripted move")
        p = row["build"]
        pet = {
            "pet_id": row["species"],
            "level": row["level"],
            "skills": list(_moves(row)),
            "build": {
                "instance": row["instance"],
                "source_sha256": row["source"]["sha256"],
                "panel": _panel(row),
                "outfit": account["outfit"],
                "snapshot": p,
            },
        }
        script = [{"turn": i, "choice": {"action_type": "skill", "skill_id": move}} for i in (1, 2)]
        sides[side] = {"team": [pet], "script": script}
        if account["title"] is not None:
            sides[side]["title_id"] = account["title"]
    plan = {
        "schema": "seertrace.private-plan/v1",
        "experiment": key,
        "region": "CN",
        "mode": "traditional-free-single",
        "client_version": None,
        "split": "development",
        "repetitions": 4,
        "first_host": "player",
        "sides": sides,
        "rules": [
            "核对私房双方、单精灵规则、无覆盖、实战面板和初始资源。每局重开。",
            "独立记录前两回合，异常干预或选择不可用时停止采样，保留缺测。",
            instruction,
        ],
    }
    _validate_draft(plan)
    return plan


def fraction_paths(hp, divisor):
    """Two isolated hits, no recovery, floor or ceil at the individual hit."""
    result = {}
    for base in ("current", "maximum"):
        for rounding in ("floor", "ceil"):
            path = [hp]
            for _ in range(2):
                n = path[-1] if base == "current" else hp
                loss = n // divisor if rounding == "floor" else -(-n // divisor)
                path.append(path[-1] - loss)
            result[f"{base}_{rounding}"] = path
    return result


def controls(accounts, eligible, cases, rules):
    left, right = (eligible[a["alias"]] for a in accounts)
    for key, a, b, move in speed_pairs(left.values(), right.values()):
        yield (
            _draft(
                key,
                accounts,
                (a, b),
                (move, move),
                "固定双方同先制，记建房方和画面房主标识。只统计首回合，次回合检查顺序变化。",
            ),
            None,
        )
    # Add a repeated exposure to the existing early/late single-use controls.
    for case in cases[accounts[0]["alias"]]["candidates"]:
        if case["effect"] != 28 or case["args"] not in ([4], [5]):
            continue
        a, b = left.get(case["attacker"]), right.get(case["target"])
        if not a or not b:
            continue
        moves = case["trigger"], case["steady"]
        check(rules.skill(moves[0])["effects"] == [[28, case["args"]]], "changed fraction effect")
        (divisor,) = case["args"]
        plan = _draft(
            f"F{divisor}",
            accounts,
            (a, b),
            moves,
            "记录每次效果前后整数体力及上限。额外伤害、回复、未命中或免疫单列。",
        )
        yield (
            plan,
            {"comparators": case["plans"], "paths": fraction_paths(_panel(b)["hp"], divisor)},
        )


def _scenario(plan, eligible):
    """Project only the simulator inputs. No aliases, operator notes or outcome."""
    teams, scripts = [], []
    for side in SIDES:
        card = plan["sides"][side]
        team = []
        for pet in card["team"]:
            build = pet["build"]
            inv = build.get("inventory", build)
            r = eligible.get(inv["instance"])
            check(r and inv["source_sha256"] == r["source"]["sha256"], "unsupported individual")
            check(
                (pet["pet_id"], pet["level"], pet["skills"], build["panel"])
                == (r["species"], r["level"], list(_moves(r)), _panel(r)),
                "changed build",
            )
            team.append({"species": r["species"], "panel": _panel(r), "kit": list(_moves(r))})
        teams.append(team)
        steps = card["script"]
        check([s["turn"] for s in steps] == list(range(1, len(steps) + 1)), "nonconsecutive turns")
        scripts.append([s["choice"] for s in steps])
    turns = list(zip(*scripts, strict=True))
    return {"teams": teams, "turns": turns}


def simulate(plans, eligible, rules):
    engine = LAB.parent / "simulator"
    files = {
        p.relative_to(engine).as_posix(): digest(p.read_bytes())
        for p in engine.rglob("*")
        if p.is_file() and p.suffix in (".mjs", ".json")
    }
    check(digest(encode(files).encode()) == ENGINE_HASH, "unexpected Fight Lab version")
    driver = Path(__file__).with_name("rehearse.mjs")
    games = {k: _scenario(v, eligible) for k, v in plans.items()}
    species = {p["species"] for g in games.values() for t in g["teams"] for p in t}
    moves = {m for g in games.values() for t in g["teams"] for p in t for m in p["kit"]}
    payload = {
        "games": games,
        "species": {str(i): rules.pets[str(i)]["type"] for i in species},
        "moves": [rules.skill(i) for i in sorted(moves)],
        "types": rules.public["types"],
        "relations": rules.public["relations"],
    }
    raw = encode(payload).encode()
    proc = subprocess.run(
        ["node", "--permission", f"--allow-fs-read={engine}", driver, engine],
        input=raw,
        check=False,
        capture_output=True,
        timeout=60,
        env={"PATH": os.environ["PATH"]},
    )
    if proc.returncode:
        raise ValueError("Fight Lab failed: " + proc.stderr.decode(errors="replace")[:800])
    runs = decode(proc.stdout)
    check(Counter(r["group"] for r in runs) == {k: 32 for k in plans}, "incomplete simulation")
    return {
        "schema": "seertrace.rehearsal/v1",
        "origin": "simulation",
        "engine": ENGINE_HASH,
        "driver": digest(driver.read_bytes()),
        "input_sha256": digest(raw),
        "runs": runs,
    }


def opening_rows(runs):
    """First-turn readouts. Only associate damage with a final, single enemy tackle."""
    for row in runs:
        turn = row["turns"][0]
        moves = turn["uses"]
        first = SIDES[moves[0][0]] if len(moves) == 2 else None
        hit = {}
        if row["group"] in ("P0", "P1") and first == "player" and moves[-1] == [1, 10001]:
            events = turn["events"]
            start = next(i for i, e in enumerate(events) if e.get("moveId") and e["side"] == 1)
            hits = [e for e in events[start + 1 :] if "damage" in e]
            if len(hits) == 1:
                hit = hits[0]
        before, after = turn["before"][0], turn["after"][0]
        loss = before["hp"] - after["hp"] if before["slot"] == after["slot"] else None
        yield (
            "simulation",
            row["group"],
            row["seed"],
            SIDES[row["challenger"]],
            row["suit"] or "panel",
            first,
            hit.get("damage"),
            hit.get("crit"),
            loss,
            after["slot"],
            after["hp"],
        )


def run(audit, handoff, out, rehearse=False):
    rules = Rules()
    accounts, rosters, cases, plans, review, sources = inputs(audit, handoff, rules)
    eligible = {alias: _eligible(rows.values(), rules) for alias, rows in rosters.items()}
    extra = {}
    for plan, fraction in controls(accounts, eligible, cases, rules):
        key = plan["experiment"]
        check(key not in plans, "duplicate group")
        plans[key] = plan
        pair = [plan["sides"][s]["team"][0]["build"] for s in SIDES]
        extra[key] = {
            "starters": [r["instance"] for r in pair],
            "speeds": [r["panel"]["spd"] for r in pair],
            "fraction": fraction,
        }
    counts = {
        "groups": len(review),
        "proposed_games": sum(r["count"] for r in review),
        "need_positions": sum(bool(r["needs_position"]) for r in review),
        "with_concerns": sum(bool(r["concerns"]) for r in review),
        "extra_drafts": len(extra),
    }
    report = dict(
        schema="seertrace.probes/v1",
        audit=audit.name,
        handoff=handoff.name,
        counts=counts,
        handoff_review=review,
        controls=extra,
        **sources,
    )
    result = None
    if rehearse:
        keys = [*BASELINE, *(k for k in extra if k.startswith("S"))]
        merged = {k: v for rows in eligible.values() for k, v in rows.items()}
        check(len(merged) == sum(map(len, eligible.values())), "duplicate instance")
        result = simulate({k: plans[k] for k in keys}, merged, rules)
        counts.update(
            simulated_groups=len(keys),
            simulated_windows=len(result["runs"]),
            simulated_turns=sum(len(r["turns"]) for r in result["runs"]),
        )
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    (out / "drafts").mkdir(mode=0o700)
    for key in extra:
        write(out / "drafts" / f"{key}.json", plans[key])
    if result:
        write(out / "simulation.json", result)
        table(
            out / "simulation.csv",
            (
                "origin",
                "group",
                "seed",
                "challenger",
                "model",
                "first_of_two_skills",
                "pilot_enemy_damage",
                "pilot_enemy_crit",
                "player_net_loss",
                "player_slot",
                "player_hp",
            ),
            opening_rows(result["runs"]),
        )
    write(out / "summary.json", report)
    return dict(output=str(out), **counts)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("audit", type=Path, help="a complete two-account resource audit")
    cli.add_argument("handoff", type=Path, help="SeerJAX private handoff directory")
    cli.add_argument(
        "--simulate", action="store_true", help="also run local Fight Lab with Node 24"
    )
    args = cli.parse_args()
    os.umask(0o077)
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d_%H%M%S_%f_probes")
    out = Path.home() / "workspace/runs/seer-trace" / stamp
    try:
        print(encode(run(args.audit, args.handoff, out, args.simulate)))
    except (ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
