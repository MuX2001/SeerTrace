"""Verify and reconcile private inventory journals offline, including interrupted reads."""

import base64
import re
from collections import defaultdict

from .resources import PAGE, PET_PARSER, POTIONS, PROJECTED, READS, SCHEMA, bags, pet, table, word
from .storage import check, digest, lines

POSITIONS = {
    0: "storage",
    3: "base",
    4: "favorite",
    5: "favorite_base",
    6: "academy",
    8: "mine",
    14: "dispatched",
    98: "training",
    99: "exploring",
}
INDEXES = (43706, 2303, 2361, 45543, 46160, 2051, 2052, 41921)


def records(raw):
    """Return the header, unique initial and final reads by command, and footer."""
    rows = list(lines(raw))
    check(bool(rows), "empty inventory")
    _, header = rows.pop(0)
    check(
        header.get("schema") == SCHEMA
        and header.get("parser") == PET_PARSER
        and re.fullmatch(r"[A-Z][A-Z0-9_]{0,31}", header["alias"]),
        "bad inventory header",
    )
    footer = rows.pop()[1] if rows and rows[-1][1].get("done") is True else None
    groups = {"initial": defaultdict(list), "final": defaultdict(list)}
    for number, row in rows:
        cmd = row["cmd"]
        check(cmd in READS and row["phase"] in groups, "unknown inventory read")
        row["line"] = number
        if cmd not in PROJECTED:
            body = base64.b64decode(row["body"], validate=True)
            check(
                len(body) == row["bytes"] and digest(body) == row["sha256"],
                "inventory body digest mismatch",
            )
            row["body"] = body
        groups[row["phase"]][cmd].append(row)
    return header, groups, footer


def pages(group, cmd):
    rows = group[cmd]
    check(rows, "missing inventory table")
    for index, r in enumerate(rows):
        start = index * PAGE
        args = {
            2303: [start, start + PAGE],
            2361: [],
            45543: [start, start + PAGE - 1],
            46160: [1, 1, start, PAGE],
        }[cmd]
        check(r["args"] == args, "unexpected or missing page")
        block = table(cmd, r["body"])
        last = index == len(rows) - 1
        check(last == (cmd == 2361 or len(block) < PAGE), "missing or excess trailing page")
        yield from block


def reconcile(group):
    """Use the position list plus the ordered bags, retaining all legacy memberships."""
    for cmd in (43706, *PROJECTED):
        check(len(group[cmd]) == 1, "missing or repeated inventory panel")
    team = bags(group[43706][0]["body"])
    roster, locations, builds, levels = {}, {}, {}, {}
    members = defaultdict(list)
    for loc, pets in team.items():
        for slot, p in enumerate(pets, 1):
            key = p["catchTime"]
            check(key not in roster, "duplicate pet in bags")
            roster[key], builds[key], levels[key] = p["id"], p, p["level"]
            locations[key] = {"location": loc, "slot": slot}
    for pid, key, position, level in pages(group, 45543):
        if position == 97:
            continue
        check(key and pid and key not in roster, "duplicate pet in position index")
        roster[key], levels[key] = pid, level
        locations[key] = {"location": POSITIONS.get(position, "other"), "position": position}
    for cmd in (2303, 2361):
        seen = set()
        for pid, bright, key, *lv in pages(group, cmd):
            check(key not in seen, "repeated instance within one listing")
            seen.add(key)
            check(roster.setdefault(key, pid) == pid, "conflicting species across lists")
            if lv:
                check(levels.setdefault(key, lv[0]) == lv[0], "conflicting level across lists")
            members[key].append({"listing": READS[cmd], "bright": bright})
            locations.setdefault(key, {"location": "unpositioned"})
    marks = {}
    for row in pages(group, 46160):
        check(row[3] not in marks, "duplicate mark key")
        marks[row[3]] = row
    profiles = {READS[c]: group[c][0].get("fields") for c in PROJECTED}
    return {
        "roster": roster,
        "levels": levels,
        "locations": locations,
        "builds": builds,
        "members": dict(members),
        "marks": marks,
        "profiles": profiles,
    }


def compare_groups(initial, final):
    return {
        READS[cmd]: (
            [r.get("fields") if cmd in PROJECTED else r["sha256"] for r in initial[cmd]]
            == [r.get("fields") if cmd in PROJECTED else r["sha256"] for r in final[cmd]]
            if initial[cmd]
            and final[cmd]
            and not any("unavailable" in r for r in initial[cmd] + final[cmd])
            else None
        )
        for cmd in INDEXES
    }


def load(paths):
    """Read a chain in capture order. Missing details never imply an empty build."""
    state = None
    last = None
    for path in paths:
        check(not state or not state["closed"], "unexpected segment after completion")
        raw = path.read_bytes()
        header, groups, footer = records(raw)
        group = groups["initial"]
        check(header.get("previous") == (state and state["digest"]), "broken snapshot chain")
        current = reconcile(group)
        if state is None:
            state = dict(
                **current,
                alias=header["alias"],
                region=header["region"],
                client_build=header["client_build"],
                segments=[],
                details={},
                sources={},
                items={},
                comparisons=[],
            )
        else:
            check(
                state["alias"] == header["alias"] and state["region"] == header["region"],
                "different account in snapshot chain",
            )
            check(all(state[k] == v for k, v in current.items()), "inventory changed between reads")
            state["comparisons"].append(compare_groups(last, group))
        last = group
        state["digest"] = digest(raw)
        state["segments"].append(
            {
                "sha256": state["digest"],
                "bag_sha256": group[43706][0]["sha256"],
                "start": header["at"],
                "end": (footer or group[2301][-1])["at"] if footer or group[2301] else None,
                "closed": bool(footer),
                "pages": {READS[k]: len(group[k]) for k in INDEXES},
            }
        )
        for row in group[2301]:
            p, stop = pet(row["body"])
            key = p["catchTime"]
            check(
                stop == len(row["body"])
                and row["args"] == [key]
                and key not in state["details"]
                and state["roster"].get(key) == p["id"]
                and state["levels"].get(key, p["level"]) == p["level"],
                "inconsistent pet detail",
            )
            check(state["builds"].get(key, p) == p, "bag and detail disagree")
            state["details"][key] = p
            state["sources"][key] = {
                "segment": len(state["segments"]),
                "line": row["line"],
                "at": row["at"],
                "sha256": row["sha256"],
            }
        for row in group[42399]:
            count, item = row["args"]
            data = row["body"]
            check(count == 1 and item in POTIONS, "unknown item query")
            if data == bytes(4):
                value = None  # no row returned
            else:
                check(word(data) == 1 and word(data, 4) == item, "inconsistent item count")
                value = word(data, 8)
            check(state["items"].setdefault(item, value) == value, "item changed between reads")
        state["closed"] = bool(footer)
        if footer:
            check(
                [row["args"] for row in group[42399]] == [[1, i] for i in POTIONS],
                "missing or repeated item query",
            )
            check(
                footer["instances"] == len(state["roster"]) == len(state["details"]),
                "missing details in completed inventory",
            )
            reconcile(groups["final"])
            state["comparisons"].append(compare_groups(group, groups["final"]))
    check(state, "no snapshots selected")
    return state
