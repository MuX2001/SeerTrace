"""Descriptive paired first-actor counts, conditional on two observed scripted skills."""

from collections import Counter, defaultdict
from math import sqrt
from statistics import NormalDist

from .model import SIDES, integer, validate
from .storage import check, digest
from .trials import plan, trial_key


def _estimate(counts):
    n = sum(counts.values())
    hits = counts["player"]
    if not n:
        return {"eligible": 0, "player_first": 0, "fraction": None, "wilson95": None}
    p = hits / n
    z = NormalDist().inv_cdf(0.975)
    denom = 1 + z**2 / n
    center = (p + z**2 / (2 * n)) / denom
    width = z * sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denom
    return {
        "eligible": n,
        "player_first": hits,
        "fraction": p,
        "wilson95": [max(0, center - width), min(1, center + width)],
    }


def _paired(views, turn, choices):
    if set(views) != set(SIDES):
        return "missing_view"
    orders = []
    for side, trace in views.items():
        row = next((r for r in trace["turns"] if r["turn"] == turn), None)
        if row is None or row["order"] != "reported":
            return "unknown_order"
        events = row["events"]
        if any(e["kind"] in ("gap", "replacement", "not_executed") for e in events):
            return "interrupted"
        intents = [e for e in events if e["kind"] == "intent" and e["side"] == side]
        if len(intents) != 1 or intents[0]["basis"] != "reported":
            return "unconfirmed_intent"
        if intents[0]["data"] != choices[side]:
            return "off_script"
        actions = [e for e in events if e["kind"] == "action"]
        if len(actions) != 2 or {e["side"] for e in actions} != set(SIDES):
            return "incomplete_or_extra_actions"
        if any(e["basis"] != "reported" or e["data"] != choices[e["side"]] for e in actions):
            return "unconfirmed_execution"
        orders.append(actions[0]["side"])
    if len(set(orders)) > 1:
        return "view_disagreement"
    return orders[0]


def study(raw, records, turn):
    """Use one preselected turn per trial. Never pool live and replay views."""
    integer(turn)
    config = plan(raw)
    fingerprint = digest(raw)
    choices = {}
    for side in SIDES:
        script = config["sides"][side]["script"]
        choices[side] = next((x["choice"] for x in script if x["turn"] == turn), None)
        check(
            choices[side] and choices[side]["action_type"] == "skill",
            "need a scripted skill for each side at the selected turn",
        )

    trials = defaultdict(dict)
    for trace in records:
        validate(trace)
        ctx = trace["context"]
        check(
            trace["origin"] == "private_live" and ctx["perspective"] in SIDES,
            "use private live player views only",
        )
        n = integer(ctx["trial"], 1)
        check(
            trace["sources"]["plan"]["sha256"] == fingerprint
            and n <= config["repetitions"]
            and trace["match_id"] == trial_key(fingerprint, n),
            "trial outside selected plan",
        )
        check(ctx["perspective"] not in trials[n], "duplicate perspective")
        trials[n][ctx["perspective"]] = trace
    counts = {s: Counter() for s in (*SIDES, "unknown")}
    exclusions, paired = {}, {}
    for n in range(1, config["repetitions"] + 1):
        views = trials[n]
        roles = {
            key: [v["context"][key] for v in views.values() if key in v["context"]]
            for key in ("host", "room_creator")
        }
        conflict = next((k for k, values in roles.items() if len(set(values)) > 1), None)
        result = f"{conflict}_conflict" if conflict else _paired(views, turn, choices)
        if result in SIDES:
            counts[next(iter(roles["host"]), "unknown")][result] += 1
            # A card is never evidence of who actually created the room or held the flag.
            paired[str(n)] = {
                "first": result,
                **{k: v[0] if len(v) == 2 else None for k, v in roles.items()},
            }
        else:
            exclusions[str(n)] = result
    return {
        "schema": "seertrace.order-study/v1",
        "plan_sha256": fingerprint,
        "scheduled": config["repetitions"],
        "turn": turn,
        "exclusions": exclusions,
        "paired": paired,
        "views_sha256": sorted(t["sources"]["input"]["sha256"] for t in records),
        "by_reported_host": {k: _estimate(v) for k, v in counts.items()},
        "condition": "both live views agree on two scripted actions, each own intent confirmed",
        "interval_assumption": "independent Bernoulli trials with fixed p per stratum",
    }
