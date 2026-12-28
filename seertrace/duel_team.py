"""Private P0/P1 lineups. Resolve the exact four individuals and undo temporary moves."""

import asyncio
import csv
import io
from dataclasses import dataclass

from . import inventory, online, pilot, probes, resources
from .model import SIDES
from .storage import check, decode, digest

DELAY = 0.5
ORDER = (("P0", 1), ("P1", 1), ("P1", 2), ("P0", 2), ("P1", 3), ("P0", 3), ("P0", 4), ("P1", 4))


def series(audit, handoff, journals, *, snapshots=None):
    hashes = decode((handoff / "sha256.json").read_bytes())
    queue = decode(probes._checked(handoff, hashes, "queue.json"))
    roles = {}
    plans = {}
    for group in ("P0", "P1"):
        (item,) = [g for g in queue["groups"] if g["id"] == group]
        plan = decode(probes._checked(handoff, hashes, item["plan"]))
        probes._validate_draft(plan)
        check(
            plan["experiment"] == group
            and plan["region"] == "CN"
            and not item["concerns"]
            and plan["mode"] == "traditional-free-multi"
            and plan["first_host"] == "player"
            and plan["repetitions"] == item["count"] == 4
            and plan["split"] == "development",
            "expected the traditional P0/P1 pilot",
        )
        if plans:
            check(item["roles"] == roles, "roles changed")
        roles = item["roles"]
        plans[group] = plan
    check(len(set(roles.values())) == 2, "two accounts required")
    meta = decode((audit / "digests.json").read_bytes())
    accounts = decode(probes._checked(audit, meta, "summary.json"))["accounts"]
    teams = {}
    for side, letter, starter in zip(SIDES, "AB", (32, 3), strict=True):
        alias = roles[side]
        (profile,) = [a for a in accounts if a["alias"] == alias]
        check(alias.isascii() and alias.isidentifier() and alias.isupper(), "invalid alias")
        raw = probes._checked(audit, meta, alias + "/pets.jsonl")
        check(digest(raw) == queue["inventory_sha256"][alias], "changed handoff roster")
        segments = {digest(p.read_bytes()): p for p in journals.glob(f"*/{alias}.jsonl")}
        snapshot = inventory.load([segments[s["sha256"]] for s in profile["segments"]])
        check(snapshot["alias"] == alias and snapshot["closed"], "incomplete inventory")
        if snapshots is not None:
            snapshots[side] = snapshot
        wanted = plans["P0"]["sides"][side]["team"]
        check(wanted == plans["P1"]["sides"][side]["team"], "P0 and P1 team mismatch")
        pets = []
        for card, species in zip(wanted, (starter, 12), strict=True):
            build = card["build"]
            inv = build["inventory"]
            (key,) = [
                k for k, v in snapshot["sources"].items() if v["sha256"] == inv["source_sha256"]
            ]
            p = snapshot["details"][key]
            check(
                p["id"] == species == card["pet_id"]
                and p["level"] == card["level"] == 100
                and snapshot["locations"][key]["location"] == "storage"
                and inv["instance"] == f"{alias}-{sorted(snapshot['roster']).index(key) + 1:04d}"
                and probes._panel({"build": p}) == build["panel"]
                and [m["id"] for m in p["skills"] if m["id"]] == card["skills"]
                and {str(m["id"]): m["pp"] for m in p["skills"] if m["id"]} == build["pp"]
                and p["hp"] == p["maxHp"] > 0
                and p["pvp_curHp"] == p["pvp_hp_total"] > 0,
                "pilot build differs from the audited individual",
            )
            pets.append(p)
        csv_raw = probes._checked(handoff, hashes, f"pilot-{letter}.csv")
        rows = list(csv.reader(io.StringIO(csv_raw.decode("utf-8-sig"))))[1:]
        for i, ((group, n), row) in enumerate(zip(ORDER, rows, strict=True), 1):
            script = plans[group]["sides"][side]["script"]
            skills = [20001 if group == "P1" and letter == "A" else 10001, 10001]
            check(
                row[:4] == [str(i), group, str(n), "A" if n % 2 else "B"]
                and [int(x.split()[-1]) for x in row[5:]] == skills
                and script
                == [
                    {"turn": t, "choice": {"action_type": "skill", "skill_id": m}}
                    for t, m in enumerate(skills, 1)
                ],
                "unexpected pilot script",
            )
        teams[side] = Team(alias, pets, snapshot["builds"], snapshot["profiles"])
    return plans, teams


@dataclass(repr=False)
class Team:
    alias: str
    target: list
    original: dict
    profiles: dict

    @property
    def keys(self):
        return [p["catchTime"] for p in self.target]


async def read(session, command, *args):
    if session.problem:
        raise online.RoomError(session.problem)
    return await session._request(resources.READS[command], command, online._words(*args))


def slots(bag, name="active"):
    return [p["catchTime"] for p in bag[name]]


def same_build(current, reference):
    # HP and PP are transient. Every other field, including skill order, must match.
    allowed = ("hp", "base_curHp", "pvp_curHp", "pve_curHp")
    if any(not 0 <= current[k] <= reference[k] for k in allowed):
        return False
    if any(
        a["id"] != b["id"] or not 0 <= a["pp"] <= b["pp"]
        for a, b in zip(current["skills"], reference["skills"], strict=True)
    ):
        return False
    updated = current | {k: reference[k] for k in (*allowed, "skills")}
    return updated == reference


async def profile(session, team):
    for command in (2051, 2052):
        data = resources.projection(command, await read(session, command, session.uid), session.uid)
        check(data == team.profiles[resources.READS[command]], "equipment changed since audit")


async def inspect(session, team, root):
    check(session.alias == team.alias and not (await session.seat()).number, "seat in use")
    raw = await read(session, 43706)
    bag = resources.bags(raw)
    pilot.write(root / f"{team.alias}.original.bag", raw)
    original = [*bag["active"], *bag["reserve"]]
    check(
        len(bag["active"]) >= 2 and list(team.original.values()) == original,
        "live lineup changed since audit",
    )
    await profile(session, team)
    for p in team.target:
        data = await read(session, 2301, p["catchTime"])
        observed, stop = resources.pet(data)
        check(stop == len(data) and same_build(observed, p), "target build changed since audit")
    found = set()
    for start in range(0, 30000, resources.PAGE):
        raw = await read(session, 45543, start, start + resources.PAGE - 1)
        rows = resources.table(45543, raw)
        for species, key, pos, level in rows:
            if key in team.keys:
                check(
                    pos == 0
                    and species == team.target[team.keys.index(key)]["id"]
                    and level == 100,
                    "target no longer in ordinary storage",
                )
                found.add(key)
        if len(rows) < resources.PAGE:
            break
        await asyncio.sleep(DELAY)
    check(found == set(team.keys), "missing stored target")
    return bag


class Lineup:
    """Only move the recorded active team and its two replacements. Keep a pet active."""

    def __init__(self, session, team, original, root):
        self.session = session
        self.team = team
        self.original = original
        self.path = root / f"{team.alias}.moves.jsonl"
        self.allowed = set(slots(original) + team.keys)
        check(len(self.allowed) == len(slots(original)) + 2, "target already active")

    async def current(self):
        bag = resources.bags(await read(self.session, 43706))
        check(bag["reserve"] == self.original["reserve"], "reserve team changed")
        active = slots(bag)
        check(
            active and len(set(active)) == len(active) and set(active) <= self.allowed,
            "unexpected active pets",
        )
        return bag

    async def _move(self, active, operation, key, other=None):
        from .storage import encode

        expected = set(active)
        if operation == "store":
            check(len(active) > 1 and key in active, "invalid deposit")
            expected.remove(key)
            cmd, params = 2304, (key, 0)
        elif operation == "take":
            check(key in self.allowed - expected and len(active) < 6, "invalid withdrawal")
            expected.add(key)
            cmd, params = 2304, (key, 1)
        else:
            check(operation == "swap" and key in active and other in active, "invalid swap")
            cmd, params = 41462, (active.index(key) + 1, key, active.index(other) + 1, other)
        with self.path.open("a", encoding="utf8") as journal:

            def write(**fields):
                print(encode(dict(at=pilot.now(), **fields)), file=journal, flush=True)

            write(operation=operation, before=active, expected=sorted(expected))
            await asyncio.sleep(DELAY)
            if self.session.problem:
                raise online.RoomError(self.session.problem)
            self.session._send(cmd, online._words(*params))
            await self.session._writer.drain()
            await asyncio.sleep(DELAY)
            bag = await self.current()
            actual = slots(bag)
            write(observed=actual)
            check(set(actual) == expected, "lineup operation not confirmed")
            return actual

    async def ensure_full(self):
        lineup = (await self.current())["active"]
        check(slots({"active": lineup}) == self.team.keys, "wrong team before recovery")
        if lineup != self.team.target:
            check(
                all(same_build(a, b) for a, b in zip(lineup, self.team.target, strict=True)),
                "build changed, recovery skipped",
            )
            await asyncio.sleep(DELAY)
            # PySeer's PET_CURE_FREE. No items, shops or paid recovery.
            await self.session._request("free team recovery", 47136)
            await asyncio.sleep(DELAY)
            check(
                (await self.current())["active"] == self.team.target, "HP/PP recovery not confirmed"
            )

    async def arrange(self, *, restore=False):
        wanted = slots(self.original) if restore else self.team.keys
        active = slots(await self.current())
        # Remove surplus from the end, adding a requested pet before removing the last.
        for key in reversed(active.copy()):
            if key in wanted:
                continue
            if len(active) == 1:
                active = await self._move(active, "take", wanted[0])
            active = await self._move(active, "store", key)
        for key in wanted:
            if key not in active:
                active = await self._move(active, "take", key)
        for i, key in enumerate(wanted):
            if active[i] != key:
                if len(wanted) == 2 and i == 0:
                    last = active[0]
                    active = await self._move(active, "store", last)
                    active = await self._move(active, "take", last)
                else:
                    active = await self._move(active, "swap", active[i], key)
                check(active[i] == key, "swap order mismatch")
        bag = await self.current()
        check(slots(bag) == wanted, "wrong final lineup")
        if restore:
            check(bag == self.original, "original lineup fields changed")
        else:
            await self.ensure_full()
