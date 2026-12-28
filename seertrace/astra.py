"""Readers for two different AstraSeer transcription formats. No simulator imports."""

from collections import defaultdict

from .model import event, integer, keys, label, trajectory
from .storage import check, decode, lines

SIDE = {"actor": "player", "foe": "enemy"}
COLORS = {"actor_white": "white", "actor_pink": "pink", "actor": "green", "foe": "green"}


def _readout(sample, phase, asset, path):
    keys(sample, ("time", "active", "foe_pct", "pp"))
    ref = {"asset": asset, "path": path, "second": sample["time"]}
    return [
        event(
            "snapshot", "player", {"phase": phase, "hp": sample["active"], "pp": sample["pp"]}, ref
        ),
        event("snapshot", "enemy", {"phase": phase, "hp_pct": sample["foe_pct"]}, ref),
    ]


def _field_turn(row, asset, path):
    # Stable sorting orders UI samples within a turn. Ties carry no precedence.
    events = []

    def add(kind, side, data, key, second, **extra):
        ref = dict(asset=asset, path=path + key, second=integer(second), **extra)
        events.append(event(kind, side, data, ref))

    stamps = row["banners"]
    keys(stamps, ("actor", "foe"))
    check(row["first"] in SIDE and stamps["actor"] != stamps["foe"], "ambiguous first banner")
    order = sorted(SIDE, key=stamps.get)
    check(row["first"] == order[0], "banner order contradicts first")
    for i, who in enumerate(order):
        key = "skill" if who == "actor" else "foe_skill"
        add(
            "action",
            SIDE[who],
            {"action_type": "skill", "skill_id": row[key]},
            "/" + key,
            stamps[who],
        )
        hit_key = "hit" if who == "actor" else "foe_hit"
        if hit_key in row:
            hit = row[hit_key]
            keys(hit, ("time", "damage"), ("from_pct", "to_pct", "active_after", "read_time"))
            check(stamps[who] <= hit["time"], "impact before banner")
            data = {"damage": hit["damage"], "action_index": i}
            data.update({k: hit[k] for k in ("from_pct", "to_pct") if k in hit})
            timing = {}
            if "active_after" in hit or "read_time" in hit:
                data["target_hp"] = hit["active_after"]
                timing["read_second"] = hit["read_time"]
                check(hit["time"] <= hit["read_time"] <= row["after"]["time"], "invalid HP time")
            target = "enemy" if who == "actor" else "player"
            add("hit", target, data, "/" + hit_key, hit["time"], **timing)

    if "boosts" in row:
        for key in ("before", "after"):
            boosts = row["boosts"]
            add(
                "stage_icons",
                "player",
                {"levels": boosts[key]},
                "/boosts/" + key,
                boosts[key + "_time"],
            )
    if "floats" in row:
        floats = row["floats"]
        keys(floats, ("time",), COLORS)
        for name, color in COLORS.items():
            if name in floats:
                side = "enemy" if name == "foe" else "player"
                add(
                    "float",
                    side,
                    {"value": floats[name], "color": color},
                    "/floats/" + name,
                    floats["time"],
                )
    events.sort(key=lambda e: e["ref"]["second"])
    check(events[-1]["ref"]["second"] <= row["after"]["time"], "event after next selection")
    events += _readout(row["after"], "next_selection", asset, path + "/after")
    return {"turn": row["turn"], "order": "reported", "events": events}


def field(blobs, sources):
    """Read the documented single-match, no-switch, 5 + 3 turn case only."""
    first, tail = decode(blobs["opening"]), decode(blobs["continuation"])
    check(
        isinstance(first, dict) and isinstance(tail, list), "expected opening object and tail array"
    )
    check(len(first["turns"]) == 5 and len(tail) == 3, "need complete 5 + 3 source fragment")
    check(first["game"] == 1 and first["bvid"] == "BV12BS3zSEg2", "unsupported field case")
    initial = first["initial"]
    start = _readout(initial, "opening", "opening", "/initial")
    start[0]["data"].update(pet_id=first["actor"], max_hp=first["max"])
    start[1]["data"]["pet_id"] = first["foe"]
    turns = []
    previous = initial
    for i, row in enumerate(first["turns"] + tail):
        check(integer(row["turn"]) == i + 1, "field turns must be 1 through 8")
        if i < 5:
            asset, path = "opening", f"/turns/{i}"
        else:
            asset, path = "continuation", f"/{i - 5}"
            for k in ("bvid", "published", "actor", "foe", "max"):
                check(row[k] == first[k], f"field identity changed at {k}")
            check(row["before"] == previous, "inconsistent shared selection window")
        turn = _field_turn(row, asset, path)
        check(turn["events"][0]["ref"]["second"] >= previous["time"], "overlapping turn windows")
        turns.append(turn)
        previous = row["after"]
    turns[0]["events"][:0] = start
    yield trajectory(
        "astra-field",
        "community_video",
        sources,
        f"{first['bvid']}/1",
        turns,
        "development",
        bvid=first["bvid"],
        cid=first["cid"],
        game=1,
        published=first["published"],
        fragment=True,
        perspective="player",
    )


def _preview_events(row, line):
    path = f"L{line}"
    ref = dict(asset="turns", path=path, **(row["ref"] or {}))
    coverage = {k: row[k] for k in ("code", "n_frames", "n_clear")}
    events = [event("coverage", None, coverage, ref)]
    check((row["code"] == "gap") == (row["ref"] is None), "unexpected gap locator")
    check(
        (row["code"] in ("timer", "waiting")) == (row["state"] is not None),
        "preview code and state disagree",
    )
    check(
        row["player_action"] is None and row["opponent_action"] is None,
        "reviewed actions need a separate reader",
    )
    if row["state"] is not None:
        keys(row["state"], ("L", "R"))
        for key, side in (("L", "player"), ("R", "enemy")):
            values = dict(row["state"][key])
            locator = ref | {"path": path + "/state/" + key}
            # The bar is a preview measurement. Portrait identity is a separate estimate.
            data = {"hp_pct": values.pop("hp_pct"), "phase": "unknown"}
            events.append(event("snapshot", side, data, locator))
            events.append(event("portrait", side, values, locator, "candidate"))
    for j, banner in enumerate(row["banners"]):
        locator = dict(
            asset="turns",
            path=f"{path}/banners/{j}",
            **{k: banner[k] for k in ("part", "frame", "second")},
        )
        data = {k: banner[k] for k in ("actor_candidate", "skill_candidate", "checked")}
        side = {"L": "player", "R": "enemy"}[banner["side"]]
        events.append(event("banner", side, data, locator, "candidate"))
    return events


def previews(blobs, sources):
    groups = defaultdict(list)
    for n, row in lines(blobs["turns"]):
        groups[(label(row["bvid"]), label(row["game"]))].append((n, row))
    check(groups, "no preview rows")
    for (bvid, game), rows in groups.items():
        first = rows[0][1]
        turns = []
        for n, row in rows:
            check(
                row["split"] == first["split"] and row["date"] == first["date"],
                f"line {n}: inconsistent match metadata",
            )
            turns.append(
                {"turn": row["turn"], "order": "unknown", "events": _preview_events(row, n)}
            )
        yield trajectory(
            "astra-previews",
            "community_video",
            sources,
            f"{bvid}/{game}",
            turns,
            first["split"],
            bvid=bvid,
            game=game,
            source_date=first["date"],
            fragment=True,
            perspective="screen_left",
        )
