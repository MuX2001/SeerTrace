"""Screen fixed builds for two-turn contrasts. These are offline drafts only."""

from . import trials
from .storage import encode

STATUS = {10, 11, 12, 14, 15, 16, 22}
TRIGGERS = STATUS | {13, 28, 39}


def plain_pets(rows, rules):
    """Full-health, level-100 candidates without visible individual modifiers."""
    for row in rows:
        p = row["build"]
        if not p or row["level"] != 100 or p["pvp_curHp"] != p["pvp_hp_total"]:
            continue
        if row["location"] not in {"storage", "favorite", "active", "reserve"}:
            continue
        book = rules.pets.get(str(row["species"]))
        ids = [s["id"] for s in p["skills"] if s["id"]]
        if not book or not ids or not set(ids) <= set(book["skills"]):
            continue
        if p["effects"] or any(p["resistance"].values()) or any(p["marks"]) or p["assistMoveId"]:
            continue
        yield row


def clean_builds(side, rules):
    for row in plain_pets(side["rows"], rules):
        p = row["build"]
        for skill in p["skills"]:
            if not skill["id"] or skill["pp"] < 2:
                continue
            rule = rules.skill(skill["id"])
            if (
                rule.get("category") != 4
                or rule["power"]
                or rule["priority"]
                or len(rule["effects"]) != 1
                or rule["bad_width"]
            ):
                continue
            eid, args = rule["effects"][0]
            if (
                eid == 4
                and args[0] in (0, 1, 2, 3)
                and args[1] == 100
                and args[2] > 0
                and rule["accuracy"] == 100
                and not rule["limitations"]
            ):
                yield row, rule


def options(side, other, rules):
    # Both parties have a non-damaging, self-only control that does not change speed.
    targets = list(clean_builds(other, rules))
    seen = set()
    for actor, control in clean_builds(side, rules):
        if actor["instance"] in seen:
            continue
        seen.add(actor["instance"])
        for skill in actor["build"]["skills"]:
            if not skill["id"] or skill["pp"] < 1:
                continue
            trigger = rules.skill(skill["id"])
            if (
                trigger.get("category") != 4
                or trigger["power"]
                or trigger["priority"]
                or len(trigger["effects"]) != 1
                or trigger["bad_width"]
            ):
                continue
            eid, args = trigger["effects"][0]
            if eid not in TRIGGERS:
                continue
            for target, steady in targets:
                diff = actor["build"]["pvp_speed_total"] - target["build"]["pvp_speed_total"]
                if diff < 25 or (eid == 13 and "草" in (target["type_name"] or "草")):
                    continue
                exclusive = actor["species"] not in other["scopes"]["all"]["species"]
                new = (eid, tuple(args)) not in other["scopes"]["all"]["variants"]
                rank = (
                    not bool(trigger["limitations"]),
                    not new,
                    not exclusive,
                    -trigger["accuracy"],
                    -diff,
                    actor["instance"],
                    target["instance"],
                )
                yield rank, actor, trigger, control, target, steady


def screen(side, other, rules):
    variants, selected = set(), []
    ranked = sorted(options(side, other, rules), key=lambda r: r[0])
    for rank, actor, trigger, control, target, steady in ranked:
        eid, args = trigger["effects"][0]
        if (eid, tuple(args)) in variants:
            continue
        variants.add((eid, tuple(args)))
        eligible = {
            (a["instance"], t["instance"])
            for _, a, m, _, t, _ in ranked
            if m["effects"][0] == [eid, args]
        }
        if eid == 13:
            expected = "若寄生生效，目标首次扣血应随施放轮平移。比较施放后、回合末和下次选招的体力与图标。满血施放者的回血可能溢出。"
        elif eid == 28:
            expected = (
                f"比较目标在触发轮和对照轮的即时体力差。按起始满血计算的候选量为 "
                f"{target['build']['pvp_hp_total']}/{args[0]}，保留实测整数和取整差异。"
            )
        elif eid == 39:
            expected = "对比目标未选技能的剩余 PP，并单列所选技能的正常消耗、归零和未执行。"
        else:
            expected = "确认实际命中与附加后，分别读取行动时、结算时、下一选招时的状态、余轮及目标能否执行。"
        selected.append(
            {
                "attacker": actor["instance"],
                "attacker_name": actor["name"],
                "target": target["instance"],
                "target_name": target["name"],
                "exclusive_species": not rank[2],
                "exclusive_variant": not rank[1],
                "trigger": trigger["id"],
                "trigger_name": trigger["name"],
                "control": control["id"],
                "control_name": control["name"],
                "steady": steady["id"],
                "steady_name": steady["name"],
                "effect": eid,
                "args": args,
                "eligible_pairs": len(eligible),
                "eligible_attackers": len({a for a, _ in eligible}),
                "accuracy": trigger["accuracy"],
                "speed_gap": -rank[4],
                "limitations": trigger["limitations"],
                "expected": expected,
                "needs_lineup": any(
                    r["location"] != "active" or r.get("slot") != 1 for r in (actor, target)
                ),
                "status": "unverified",
                "plans": [],
            }
        )
    return {
        "pairs_screened_in": len({(a["instance"], t["instance"]) for _, a, _, _, t, _ in ranked}),
        "candidates": selected,
    }


def draft(case, sides, reverse):
    """Separate the two arms. Scheduling alternates the host inside each arm."""
    config = {
        "schema": "seertrace.private-plan/v1",
        "experiment": "待核对草案，触发轮为" + ("2" if reverse else "1"),
        "mode": "traditional-free-unverified",
        "region": "CN",
        "client_version": "unverified",
        "first_host": "player",
        "split": "development",
        "repetitions": 2,
        "rules": [
            "不得直接开战。先核对双方客户端、私房规则、完整队伍、套装和初始读数。",
            "只交换触发与对照轮次。记录命中、执行、结算和下轮选招。意外换人或其他干预单列。",
        ],
        "sides": {},
    }
    actions = [case["trigger"], case["control"]]
    roles = [
        ("player", case["attacker"], actions[::-1] if reverse else actions),
        ("enemy", case["target"], [case["steady"]] * 2),
    ]
    for side, (role, instance, moves) in zip(sides, roles, strict=True):
        r = next(p for p in side["rows"] if p["instance"] == instance)
        p = r["build"]
        team = {
            "pet_id": r["species"],
            "level": r["level"],
            "skills": [s["id"] for s in p["skills"] if s["id"]],
            "build": {**p, "instance": instance, "outfit": side["panels"].get("clothes")},
        }
        config["sides"][role] = {
            "team": [team],
            "script": [
                {"turn": i, "choice": {"action_type": "skill", "skill_id": sid}}
                for i, sid in enumerate(moves, 1)
            ],
        }
        if side["panels"].get("title") is not None:
            config["sides"][role]["title_id"] = side["panels"]["title"]
    return trials.plan(encode(config).encode())
