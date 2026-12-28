"""Offline readers for account history, Sequ and DeepSee-R exports."""

from collections import Counter

from .model import ACTIONS, SIDES, event, integer, keys, label, trajectory
from .storage import check, decode, digest
from .unity import Reader

_DRAFT = ("meBanInfos", "mePickInfos", "foeBanInfos", "foePickInfos")


def read_history(raw):
    """Decode a CN history reply. Keep actor IDs and replay references private."""
    src = Reader(raw)
    rows = []
    for _ in range(src.count(170)):  # 50 bytes, 26 words and four array counts
        offset = src.pos
        name = src.take(50).rstrip(b"\0")
        mode, turns, finish, winner, me, foe = src.words(6)
        row = {
            "offset": offset,
            "video": name,
            "mode": mode,
            "totalTurn": turns,
            "finishTm": finish,
            "winner": winner,
            "me": me,
            "foe": foe,
        }
        for side in ("self", "opponent"):
            before, score, after, new_score, title = src.words(5)
            row[side] = {
                "rank_before": before,
                "score_before": score,
                "rank_after": after,
                "score_after": new_score,
                "title_id": title,
                "parts": list(src.words(5)),
            }
        for key in _DRAFT:
            row[key] = list(src.words(src.count(4)))
        rows.append(row)
    src.done()
    return rows


def cn_history(blobs, sources):
    rows = read_history(blobs["input"])
    entries = []
    for row in rows:
        entry = _entry(row, row["video"], f"byte/{row['offset']}")
        result = None
        if row["winner"] and row["me"] != row["foe"]:
            if row["winner"] == row["me"]:
                result = "win"
            elif row["winner"] == row["foe"]:
                result = "loss"
        entry.update(result=result, opponent=row["opponent"], self=row["self"])
        entries.append(entry)
    yield _index("cn-history", sources, entries)


def _uint32(n):
    check(integer(n) < 2**32, "expected uint32")
    return n


def history(blobs, sources):
    """One manifest per saved history response, including successful empty lists."""
    reply = decode(blobs["input"])
    check(reply["success"] is True and reply["code"] == 200, "failed history response")
    records = reply["data"]["recordList"]
    check(isinstance(records, list), "expected data.recordList")
    entries = []
    for i, record in enumerate(records):
        video = record["videoName"]
        check(isinstance(video, str), "expected videoName string")
        entries.append(
            _entry(record, video.encode() if video.strip() else b"", f"/data/recordList/{i}")
        )
    yield _index("sequ", sources, entries)


def _entry(record, video, path):
    row = {
        "path": path,
        "video_name_sha256": digest(video) if video.strip() else None,
        "mode_code": _uint32(record["mode"]),
        "total_turn": _uint32(record["totalTurn"]),
        "finish_tm_raw": _uint32(record["finishTm"]),
    }
    # The four lists are opaque integer sequences. Preserve order and zeros.
    for key in _DRAFT:
        values = record.get(key)
        if values is not None:
            check(isinstance(values, list), "expected ban/pick array")
            row[key] = [_uint32(n) for n in values]
    return row


def _index(adapter, sources, entries):
    counts = Counter(row["video_name_sha256"] for row in entries)
    for row in entries:
        token = row["video_name_sha256"]
        row["name_occurrences"] = counts[token] if token else None
    return {
        "schema": "seertrace.history/v1",
        "adapter": adapter,
        "sources": sources,
        "entries": entries,
    }


def _action(raw, kind, path):
    action_type = raw["action_type"]
    check(action_type in ACTIONS, "unsupported DeepSee-R action")
    key = ACTIONS[action_type]
    data = {"action_type": action_type, key: raw[key]}
    if kind == "action" and raw.get("not_executed"):
        kind = "not_executed"
    # Clicks are the local player's own input when the side is omitted.
    side = raw.get("side", "player") if kind == "intent" else raw["side"]
    return event(kind, side, data, {"asset": "input", "path": path})


def _take(raw, fields):
    return {k: raw[k] for k in fields if raw.get(k) is not None}


def _snapshot(raw):
    data = _take(raw, ("pet_id", "hp", "max_hp", "stages", "statuses"))
    if raw.get("shown_pp"):
        pp = {}
        for item in raw["shown_pp"]:
            key = str(integer(item["id"], 1))
            check(key not in pp, "ambiguous PP skill id")
            pp[key] = item["pp"]
        data["pp"] = pp
    return data


def deepsee(blobs, sources):
    """One final cleaned battle object. Snapshots, advice and raw logs are distinct formats."""
    record = decode(blobs["input"])
    check(
        isinstance(record.get("turns"), list) and record["turns"] and "battle_id" in record,
        "expected a single cleaned battle_<n>.json",
    )
    turns = []
    for i, row in enumerate(record["turns"]):
        base = f"/turns/{i}"
        events = []
        if row.get("clicked") is not None:
            events.append(_action(row["clicked"], "intent", base + "/clicked"))
        for key, kind in (("replacements", "replacement"), ("actions", "action")):
            for j, raw in enumerate(row.get(key, [])):
                events.append(_action(raw, kind, f"{base}/{key}/{j}"))
        # Array order is retained. The producer's 'first' field is separate evidence.
        if row.get("first") is not None:
            events.append(
                event("first", row["first"], {}, {"asset": "input", "path": base + "/first"})
            )
        for j, result in enumerate(row.get("results", [])):
            data = _take(
                result,
                (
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
            if data:
                events.append(
                    event(
                        "result",
                        result["side"],
                        data,
                        {"asset": "input", "path": f"{base}/results/{j}"},
                    )
                )
        state = row.get("state", {})
        keys(state, optional=SIDES)
        for side in SIDES:
            if state.get(side) is not None and (data := _snapshot(state[side])):
                events.append(
                    event(
                        "snapshot",
                        side,
                        dict(phase="turn_end", **data),
                        {"asset": "input", "path": f"{base}/state/{side}"},
                    )
                )
        if not events:
            events.append(
                event(
                    "gap", None, {"reason": "no supported fields"}, {"asset": "input", "path": base}
                )
            )
        turns.append(
            dict(turn=row["turn"], order="unknown", events=events, **_take(row, ("server_round",)))
        )
    result = record.get("result") or {}
    if result.get("winner") in (*SIDES, "draw"):
        turns[-1]["events"].append(
            event("end", None, {"winner": result["winner"]}, {"asset": "input", "path": "/result"})
        )
    context = _take(record, ("rule_mode", "fight_type"))
    if "rule_mode" in context:
        label(context["rule_mode"])
    if "fight_type" in context:
        integer(context["fight_type"])
    # Exported game numbers are reset on every bundle and timestamps can be relative.
    yield trajectory(
        "deepsee",
        "local_capture",
        sources,
        "file/" + sources["input"]["sha256"],
        turns,
        perspective="player",
        **context,
    )
