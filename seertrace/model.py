"""The executable v1 contract. A source report may be incomplete or mistaken."""

import re

from .storage import check

SCHEMA = "seertrace.trajectory/v1"
SIDES = ("player", "enemy")
SPLITS = ("development", "fit", "holdout", "external", "unsplit")
CONTEXT = ("region", "mode", "client_version", "played_at")
PHASES = (
    "opening",
    "settlement",
    "selection",
    "impact",
    "post_action",
    "turn_end",
    "next_selection",
    "unknown",
)
STATS = ("atk", "def", "sp_atk", "sp_def", "spd", "acc")
ACTIONS = {"skill": "skill_id", "item": "item_id", "switch": "to_pet_id"}
SOURCES = {
    "unity": ("unity_replay",),
    "astra-field": ("community_video",),
    "astra-previews": ("community_video",),
    "notes": ("private_live", "unity_replay_view", "simulation", "fixture"),
    "deepsee": ("local_capture",),
}


def keys(obj, required=(), optional=()):
    check(isinstance(obj, dict), "expected an object")
    check(set(required) <= obj.keys(), f"missing one of {required}")
    check(
        obj.keys() <= set(required) | set(optional),
        f"unknown field, expected {required} or {optional}",
    )


def integer(n, minimum=0):
    check(type(n) is int and n >= minimum, f"expected integer >= {minimum}")
    return n


def label(value):
    check(
        isinstance(value, str)
        and 0 < len(value) <= 160
        and value.isprintable()
        and value.strip() == value,
        "invalid label",
    )
    return value


def percent(value):
    check(type(value) in (int, float) and 0 <= value <= 100, "expected percentage")


def event(kind, side, data, ref, basis="reported"):
    return {"kind": kind, "side": side, "data": data, "ref": ref, "basis": basis}


def trajectory(adapter, origin, sources, match_id, turns, split="unsplit", **context):
    return {
        "schema": SCHEMA,
        "adapter": adapter,
        "origin": origin,
        "sources": sources,
        "match_id": match_id,
        "split": split,
        "context": dict.fromkeys(CONTEXT) | context,
        "turns": turns,
    }


def action(data):
    kind = data.get("action_type")
    check(isinstance(kind, str) and kind in ACTIONS, "unsupported action")
    key = ACTIONS[kind]
    keys(data, ("action_type", key), ("slot",))
    integer(data[key], 1)
    if "slot" in data:
        check(kind == "switch", "slot only applies to a switch")
        integer(data["slot"], 1)


def snapshot(data):
    keys(
        data,
        ("phase",),
        ("pet_id", "slot", "hp", "max_hp", "hp_pct", "stages", "pp", "statuses", "signs"),
    )
    check(data["phase"] in PHASES and len(data) > 1, "invalid or empty snapshot")
    for key in ("pet_id", "slot", "hp", "max_hp"):
        if key in data:
            integer(data[key], 0 if key == "hp" else 1)
    if "hp_pct" in data:
        percent(data["hp_pct"])
    if "pp" in data:
        check(isinstance(data["pp"], dict) and data["pp"], "expected PP by skill id")
        for skill, pp in data["pp"].items():
            check(re.fullmatch("[1-9][0-9]*", skill), "invalid skill id")
            integer(pp)
    if "stages" in data:
        keys(data["stages"], optional=STATS)
        check(data["stages"], "missing stage values")
        for stage in data["stages"].values():
            check(integer(stage, -6) <= 6, "unsupported stage")
    for key, attrs in (("statuses", ("turns",)), ("signs", ("lv", "rounds", "sp_value"))):
        if key in data:
            check(isinstance(data[key], list), "expected list")
            for item in data[key]:
                keys(item, ("id",), attrs)
                for value in item.values():
                    integer(value)


def _payload(kind, data):
    check(isinstance(data, dict), "invalid event data")
    if kind in ("action", "intent", "replacement", "not_executed"):
        action(data)
        if kind == "replacement":
            check(data["action_type"] == "switch", "expected a replacement switch")
    elif kind == "roster":
        keys(data, ("slot", "pet_id", "level", "hp", "max_hp", "stats"), ("pp",))
        keys(data["stats"], STATS[:5])
        for value in data["stats"].values():
            integer(value)
        integer(data["level"], 1)
        snapshot(
            {"phase": "unknown", **{k: v for k, v in data.items() if k not in ("stats", "level")}}
        )
    elif kind == "draft":
        small = "first_two" in data
        first = "first_two" if small else "first_three"
        keys(data, ("pool", first, "selected"))
        sizes = {
            "pool": range(5, 13) if small else (12,),
            first: (2 if small else 3,),
            "selected": (3 if small else 6,),
        }
        for key, valid in sizes.items():
            check(isinstance(data[key], list) and len(data[key]) in valid, "invalid draft list")
            for pet in data[key]:
                integer(pet, 1)
    elif kind == "attack_block":
        keys(
            data,
            (
                "pet_id",
                "slot",
                "skill_id",
                "atk_times",
                "hurt",
                "real_hurt",
                "gain_raw",
                "crit",
                "priority",
                "hp",
                "max_hp",
            ),
        )
        for n in data.values():
            integer(n)
    elif kind == "phase":
        keys(
            data, ("stage_code", "round", "buff_counts", "pet_id", "slot", "statuses"), ("stages",)
        )
        integer(data["stage_code"])
        integer(data["round"])
        check(
            isinstance(data["buff_counts"], list) and len(data["buff_counts"]) == 2,
            "invalid buff counts",
        )
        for n in data["buff_counts"]:
            integer(n)
        snapshot(
            {
                "phase": "unknown",
                **{k: v for k, v in data.items() if k in ("pet_id", "slot", "statuses", "stages")},
            }
        )
    elif kind == "change":
        keys(data, ("pet_id", "slot", "hp", "max_hp", "signs"), ("pp",))
        snapshot({"phase": "unknown", **data})
    elif kind == "item_record":
        keys(data, ("item_id", "hp_raw", "delta_raw", "round_raw"))
        for n in data.values():
            integer(n)
    elif kind == "first":
        keys(data)
    elif kind == "result":
        keys(
            data,
            optional=(
                "hurt",
                "real_hurt",
                "heal",
                "crit",
                "times",
                "restraint",
                "used",
                "priority",
                "extra_hurt",
                "shield_left",
            ),
        )
        check(data and all(type(v) in (bool, int) for v in data.values()), "invalid result fields")
    elif kind == "snapshot":
        snapshot(data)
    elif kind == "hit":
        keys(data, ("damage",), ("action_index", "from_pct", "to_pct", "target_hp", "atk_times"))
        for key, value in data.items():
            if key.endswith("_pct"):
                percent(value)
            else:
                integer(value)
    elif kind == "float":
        keys(data, ("color", "value"))
        check(data["color"] in ("white", "green", "pink", "red"), "unknown color")
        check(type(data["value"]) is int, "expected signed display amount")
    elif kind == "stage_icons":
        keys(data, ("levels",))
        check(isinstance(data["levels"], list) and len(data["levels"]) == 6, "expected six icons")
        for value in data["levels"]:
            check(integer(value, -6) <= 6, "invalid icon level")
    elif kind == "coverage":
        keys(data, ("code", "n_frames", "n_clear"))
        check(
            data["code"]
            in (
                "timer",
                "waiting",
                "unclear_turn",
                "no_decision",
                "unclear_state",
                "state_conflict",
                "gap",
            ),
            "unsupported coverage",
        )
        check(integer(data["n_clear"]) <= integer(data["n_frames"]), "invalid frame count")
    elif kind == "portrait":
        keys(data, ("portrait",), ("id_candidate", "id_method"))
        check(re.fullmatch("[LR][0-9]+", data["portrait"]), "invalid portrait")
        if data.get("id_candidate") is not None:
            integer(data["id_candidate"], 1)
        if "id_method" in data:
            label(data["id_method"])
    elif kind == "banner":
        keys(data, ("actor_candidate", "skill_candidate", "checked"))
        integer(data["actor_candidate"], 1)
        integer(data["skill_candidate"], 1)
        label(data["checked"])
    elif kind == "end":
        keys(data, ("winner",), ("marker_side", "declared_rounds", "marker_actor_raw"))
        if len(data) > 1:
            check("marker_side" in data and "declared_rounds" in data, "incomplete marker")
            if "marker_actor_raw" in data:
                check(
                    integer(data["marker_actor_raw"]) == 0 and data["marker_side"] is None,
                    "invalid unassigned marker",
                )
            else:
                check(data["marker_side"] in SIDES, "unexpected marker side")
            integer(data["declared_rounds"])
        check(data["winner"] in (*SIDES, "draw", None), "invalid result")
    elif kind == "gap":
        keys(data, ("reason",))
        label(data["reason"])
    else:
        raise ValueError("unknown event kind")


def validate(trace):
    keys(trace, ("schema", "adapter", "origin", "sources", "match_id", "split", "context", "turns"))
    check(trace["schema"] == SCHEMA, "unsupported schema")
    check(trace["origin"] in SOURCES.get(trace["adapter"], ()), "invalid adapter or origin")
    check(trace["split"] in SPLITS, "invalid split")
    label(trace["match_id"])
    ctx = trace["context"]
    keys(
        ctx,
        CONTEXT,
        (
            "bvid",
            "game",
            "cid",
            "published",
            "source_date",
            "perspective",
            "trial",
            "host",
            "room_creator",
            "fragment",
            "rule_mode",
            "fight_type",
            "mode_code",
            "frame_count",
            "attack_tail_bytes",
        ),
    )
    for key in CONTEXT:
        if ctx[key] is not None:
            label(ctx[key])
    for key in ("host", "room_creator"):
        if key in ctx:
            check(ctx[key] in SIDES, "invalid role")
    if trace["adapter"] == "unity":
        check(re.fullmatch(r"unity/[a-f0-9]{64}", trace["match_id"]), "invalid native group")
        check(type(ctx.get("fragment")) is bool, "missing fragment status")
        check(ctx.get("attack_tail_bytes") in (44, 48), "unknown attack layout")
        integer(ctx.get("frame_count"), 1)
    sources = trace["sources"]
    check(isinstance(sources, dict) and sources, "missing evidence")
    for source in sources.values():
        keys(source, ("sha256", "bytes"))
        check(re.fullmatch("[a-f0-9]{64}", source["sha256"]), "bad sha256")
        integer(source["bytes"], 1)

    turns = trace["turns"]
    check(isinstance(turns, list) and turns, "missing turns")
    last = -1
    ended = False
    for turn in turns:
        keys(turn, ("turn", "order", "events"), ("server_round",))
        last_turn = integer(turn["turn"])
        check(last_turn > last, "repeated or decreasing turn")
        last = last_turn
        if "server_round" in turn:
            integer(turn["server_round"])
        orders = ("source",) if trace["adapter"] == "unity" else ("reported", "unknown")
        check(turn["order"] in orders, "unknown order label")
        check(isinstance(turn["events"], list) and turn["events"], "empty turn, record a gap")
        actions = []
        for e in turn["events"]:
            keys(e, ("kind", "side", "data", "basis", "ref"))
            check(not ended, "event after battle end")
            kind, side, basis = e["kind"], e["side"], e["basis"]
            check(
                side is None if kind in ("end", "gap", "coverage") else side in SIDES,
                "invalid side",
            )
            check(basis in ("reported", "candidate", "inferred"), "unknown evidence basis")
            if kind in ("draft", "roster", "phase", "item_record", "attack_block", "change"):
                check(trace["adapter"] == "unity", "native-only event")
            if kind in ("portrait", "banner"):
                check(basis == "candidate", "unconfirmed identifier")
            ref = e["ref"]
            keys(ref, ("asset", "path"), ("second", "frame", "part", "read_second"))
            check(ref["asset"] in sources, "unknown evidence asset")
            label(ref["path"])
            for field in ("part", "frame", "second", "read_second"):
                if field in ref:
                    integer(ref[field])
            _payload(kind, e["data"])
            if kind == "action":
                actions.append(e)
            if kind == "hit" and "action_index" in e["data"]:
                i = e["data"]["action_index"]
                check(
                    i < len(actions) and actions[i]["data"]["action_type"] == "skill",
                    "hit must refer to a preceding skill",
                )
                check(actions[i]["side"] != side, "expected opposing target for linked hit")
            ended = kind == "end"
    return trace
