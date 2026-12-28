"""One-way calibration views. Never hydrate or modify an observation."""

from collections import Counter, defaultdict
from decimal import Decimal

from .model import integer, validate
from .storage import check, digest, encode


def _trace_digest(trace):
    return digest(encode(trace).encode())


def project(trace, *, native_fields=False):
    """Lossy allowlist for the offline seerjax.replay reader."""
    validate(trace)
    check(trace["origin"] not in ("fixture", "simulation"), "expected an observation source")
    check(not native_fields or trace["origin"] == "unity_replay", "native fields require Unity")
    out = {"turns": []}
    skipped = Counter()
    opening = {"type": "battle_begin"}
    for group in trace["turns"]:
        row = {"turn": group["turn"]}
        actions = [e for e in group["events"] if e["kind"] == "action"]
        ordered = group["order"] == "reported" and all(a["basis"] == "reported" for a in actions)
        hits = defaultdict(list)
        for e in group["events"]:
            data, kind, side = e["data"], e["kind"], e["side"]
            if e["basis"] != "reported":
                skipped[e["basis"]] += 1
            elif native_fields and kind == "attack_block" and data["skill_id"]:
                row.setdefault("actions", []).append(
                    {
                        "side": side,
                        "action_type": "skill",
                        "skill_id": data["skill_id"],
                        "damage": data["hurt"],
                        "atk_times": data["atk_times"],
                        "priority": data["priority"],
                    }
                )
            elif native_fields and kind == "item_record":
                row.setdefault("actions", []).append(
                    {"side": side, "action_type": "item", "item_id": data["item_id"]}
                )
            elif kind == "action" and ordered:
                row.setdefault("actions", []).append(
                    {k: v for k, v in data.items() if k != "slot"} | {"side": side}
                )
            elif kind == "hit" and ordered and "action_index" in data:
                hits[data["action_index"]].append(data)
            elif kind == "snapshot":
                phase = data["phase"]
                if phase == "opening" and "pet_id" in data:
                    key = side + "_pet"
                    check(key not in opening, "multiple openings")
                    opening[key] = data["pet_id"]
                    continue
                slot = {"turn_end": "state", "settlement": "state", "next_selection": "hp"}.get(
                    phase
                )
                fields = ("hp", "max_hp", "pet_id", "stages", "statuses", "signs")
                values = {k: data[k] for k in fields if k in data}
                if not slot or not values:
                    skipped["snapshot"] += 1
                    continue
                states = row.setdefault(slot, {})
                check(side not in states, "ambiguous snapshots at same phase")
                states[side] = values
            else:
                skipped[kind] += 1
        for i, linked in hits.items():
            if len(linked) != 1:
                skipped["multiple_hits"] += len(linked)
                continue
            for k in ("damage", "target_hp", "atk_times"):
                if k in linked[0]:
                    row["actions"][i][k] = linked[0][k]
        if len(row) > 1:
            out["turns"].append(row)
        else:
            skipped["turn_without_projection"] += 1
    check(out["turns"], "no comparable observations")
    if len(opening) > 1:
        out["events"] = [opening]
    out["seertrace"] = {
        "schema": "seertrace.projection/v1",
        "origin": trace["origin"],
        "split": trace["split"],
        "trajectory_sha256": _trace_digest(trace),
        "calibration_only": True,
        "skipped": dict(skipped),
    }
    if trace["origin"] == "unity_replay":
        out["seertrace"]["native_fields"] = native_fields
        out["seertrace"]["fragment"] = trace["context"]["fragment"]
    return out


def _tenths(pct):
    value = Decimal(str(pct)) * 10
    check(value == int(value), "expected at most one decimal place")
    return int(value)


def _window(cap, p, nearest):
    """Closed integer HP interval for a displayed p/10 percent, no floating point."""
    lower = 2 * p - int(nearest)
    lo = (lower * cap + 1999) // 2000
    hi = ((lower + 2) * cap - 1) // 2000
    return max(0, lo), min(cap, hi)


def compatible(cap, start, stop, damage, nearest):
    before = _window(cap, start, nearest)
    after = _window(cap, stop, nearest)
    return max(before[0], after[0] + damage) <= min(before[1], after[1] + damage)


def field_hp(trace, limit):
    """Conditional feasible sets for the fixed Astra segment with a single opponent."""
    validate(trace)
    check(trace["adapter"] == "astra-field", "requires the no-switch Astra field segment")
    integer(limit, 1)
    impacts = []
    for turn in trace["turns"]:
        for index, e in enumerate(turn["events"]):
            d = e["data"]
            if (
                e["kind"] == "hit"
                and e["side"] == "enemy"
                and e["basis"] == "reported"
                and "from_pct" in d
                and "to_pct" in d
            ):
                impacts.append(
                    (turn["turn"], index, _tenths(d["from_pct"]), _tenths(d["to_pct"]), d["damage"])
                )
    check(impacts, "missing paired HP percentages")
    result = {}
    for method, nearest in (("nearest_half_up", True), ("floor", False)):
        per_hit = []
        joint = set(range(1, limit + 1))
        for turn, index, start, stop, damage in impacts:
            caps = [
                cap for cap in range(1, limit + 1) if compatible(cap, start, stop, damage, nearest)
            ]
            joint.intersection_update(caps)
            per_hit.append({"turn": turn, "event_index": index, "candidates": caps})
        result[method] = {"impacts": per_hit, "joint": sorted(joint)}
    return {
        "schema": "seertrace.hp-inference/v1",
        "basis": "inferred",
        "trajectory_sha256": _trace_digest(trace),
        "max_hp_search": [1, limit],
        "assumptions": [
            "constant opponent and cap",
            "one display rule at 0.1 percent",
            "red amount equals integer HP lost during each impact",
            "no constraints between windows beyond shared cap and rounding",
        ],
        "methods": result,
    }
