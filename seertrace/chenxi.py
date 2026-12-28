"""Conditional HP ledger for the plain, zero-resistance SeerJAX private duels.

The input is observed hit order and red damage. Nothing here predicts hit chance,
attack damage or critical hits. An empty HP block is not an observed zero.
"""

from .model import SIDES
from .storage import check

BROTHERS = frozenset({2512, 2520, 2530})
ATTACKS = {10001, 10003, 10005, 10008, 10009}
VARIANTS = (
    "dynamic",
    "no_peach",
    "fixed_first",
    "start_hp",
    "pre_hit",
    "early_peach",
    "exact_half",
    "hits_only",
    "zero_fixed_only",
)


def peach(reserve):
    return 15 * len(BROTHERS.intersection(reserve))


def settle(hp, caps, blocks, reserve, variant="dynamic"):
    """One step conditional on the two attack records, with explicit alternatives."""
    check(
        variant in VARIANTS and sorted(r["side"] for r in blocks) == sorted(SIDES),
        "unknown model or participants",
    )
    current = hp.copy()
    rows = {}
    for side in SIDES:
        check(0 < hp[side] <= caps[side], "missing pre-action HP")
        rows[side] = {
            "before": hp[side],
            "cap": caps[side],
            "red": 0,
            "heal": 0,
            "fixed": 0,
            "peach": 0,
            "peach_applied": 0,
        }

    def recover():
        for side, row in rows.items():
            if current[side] > 0 and variant != "no_peach":
                row["peach"] = peach(reserve[side])
                row["peach_applied"] = min(row["peach"], caps[side] - current[side])
                current[side] += row["peach_applied"]

    if variant == "early_peach":
        recover()
    for block in blocks:
        source = block["side"]
        target = SIDES[1 - SIDES.index(source)]
        check(
            block["skill_id"] in ATTACKS | {0, 20001}
            and not block["gain_raw"]
            and not block["real_hurt"],
            "unsupported damage channel",
        )
        if block["skill_id"] not in ATTACKS or (variant == "hits_only" and not block["atk_times"]):
            check(not block["hurt"], "unexpected red damage")
            continue
        row = rows[target]
        row["red"] = block["hurt"]
        current[target] = max(0, current[target] - row["red"])
        row["post_red"] = current[target]
        if not current[target]:
            continue
        actor_hp = hp[source] if variant == "start_hp" else current[source]
        row["fixed"] = 200 if actor_hp * 2 > caps[source] else 100
        if variant == "fixed_first":
            current[target] = max(0, current[target] - row["fixed"])
        if current[target] and not (variant == "zero_fixed_only" and not block["atk_times"]):
            check_hp = hp[target] if variant == "pre_hit" else current[target]
            low = check_hp < caps[target] // 2
            if variant == "exact_half":
                low = check_hp * 2 < caps[target]
            row["heal"] = 200 if low else 100
            current[target] = min(caps[target], current[target] + row["heal"])
        if variant != "fixed_first":
            current[target] = max(0, current[target] - row["fixed"])
    if variant != "early_peach":
        recover()
    for side, row in rows.items():
        row["prediction"] = current[side]
    return rows
