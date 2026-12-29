"""J0/J1 use the same individual, without its three bound marks and the suit bonus."""

import asyncio
from dataclasses import replace

from . import duel, pilot, probes, resources
from .duel_team import DELAY, read, slots
from .storage import check

GROUPS = {"J0", "J1"}
HOLES = ("abilityMark", "skillMark", "commonMark")
MARKS = (41003, 40763, 41003)
OUTFIT = [1301040, 1301038, 1301036, 1301035, 1301037]


def bind(root, plans, teams):
    """Use the measured bag for both the live card and the offline roster check."""
    check(set(plans) <= GROUPS, "unexpected speed group")
    active = resources.bags((root / "priority.bag").read_bytes())["active"]
    for g, plan in plans.items():
        team = teams[g]["player"]
        p = active[0]
        rival = teams[g]["enemy"].target[0]
        check(
            slots({"active": active}) == team.keys
            and [v["id"] for v in active] == [4697, 12]
            and all(
                v["skills"] == orig["skills"]
                and v["effects"] == orig["effects"]
                and v["pvp_curHp"] == v["pvp_hp_total"] > 0
                for v, orig in zip(active, team.target, strict=True)
            )
            and not any(p[k] for k in HOLES)
            and p["pvp_speed_total"] < rival["pvp_speed_total"],
            "adjusted lineup or speed not confirmed",
        )
        teams[g]["player"] = replace(team, target=active)
        for idx, card in enumerate(plan["sides"]["player"]["team"]):
            build = card["build"]
            build["panel"] = probes._panel({"build": active[idx]})
            mods = build["modifiers"]
            mods["outfit"] = mods["outfit"][:-1]
            if idx == 0:
                mods["marks"] = []
        plan["rules"].append(
            "A removes three bound marks and the belt. Inventory records the audited build."
        )


class Speed:
    def __init__(self, manager, team):
        self.m = manager
        self.team = team
        self.pet = team.target[0]
        self.key = self.pet["catchTime"]
        check(
            team.alias == "BETA"
            and self.pet["id"] == 4697
            and team.profiles["outfit"] == {"clothes": OUTFIT, "fire": 0},
            "wrong speed target",
        )

    async def check_marks(self):
        ids = {self.pet[h]: (i, MARKS[i]) for i, h in enumerate(HOLES)}
        for start in range(0, 30000, resources.PAGE):
            rows = resources.table(
                46160, await read(self.m.session, 46160, 1, 1, start, resources.PAGE)
            )
            for row in rows:
                if row[3] in ids:
                    hole, mark = ids.pop(row[3])
                    check(
                        row[:3] == (mark, self.key, hole)
                        and row[4:6] == (4697, 28906 if hole == 1 else 0),
                        "original bound mark differs",
                    )
            if not ids or len(rows) < resources.PAGE:
                break
            await asyncio.sleep(DELAY)
        check(not ids, "missing original mark")

    async def set_outfit(self, clothes):
        # 2051 can be stale. Slot two keeps its marks, so its PvP totals isolate
        # the belt change even with an empty reserve. Recheck 2051 after reconnect.
        await self.m.move(2604, len(clothes), *clothes)
        restore = clothes == OUTFIT
        delta = 0 if restore else -60
        partner = self.team.target[1]
        for _ in range(6):
            bag = await self.lineup(restore)
            observed = bag["active"][1]
            if all(
                observed[k] == partner[k] + delta for k in ("pvp_hp_total", "pvp_speed_total")
            ) and (not bag["reserve"] or bag["reserve"] == self.m.original["reserve"]):
                return
            await asyncio.sleep(1)
        raise ValueError("outfit not confirmed")

    async def lineup(self, restore):
        bag = resources.bags(await read(self.m.session, 43706))
        # An interrupted v1 adjustment may still have the original reserves.
        check(
            slots(bag) == self.team.keys
            and (
                not bag["reserve"]
                or (restore and slots(bag, "reserve") == slots(self.m.original, "reserve"))
            ),
            "lineup changed while adjusting speed",
        )
        return bag

    async def marks(self, restore):
        pet = (await self.lineup(restore))["active"][0]
        for index, h in enumerate(HOLES):
            desired = self.pet[h] if restore else 0
            check(pet[h] in (0, self.pet[h]), "unexpected mark")
            if pet[h] != desired:
                if restore and index == 1:
                    # Removing the mark clears the equipped skill on the existing gem.
                    # Restore its audited assignment to the same pet and existing move.
                    check(28906 in [m["id"] for m in pet["skills"]], "missing original skill")
                    await self.m.move(41190, desired, self.key, 4697, 28906)
                await self.m.move(2359, self.key, index, MARKS[index] if restore else 0, desired)
                pet = (await self.lineup(restore))["active"][0]
                check(pet[h] == desired, "mark slot not confirmed")

    async def recover(self):
        await asyncio.sleep(DELAY)
        await self.m.session._request("free team recovery", 47136)
        await asyncio.sleep(DELAY)

    async def apply(self, plans, teams):
        await self.check_marks()
        await self.m.select(self.team)
        pilot.write(
            self.m.root / "speed-start.json", {"pet": 4697, "marks": MARKS, "outfit": OUTFIT}
        )
        await self.marks(False)
        await self.set_outfit(OUTFIT[:-1])
        await self.recover()
        data = pilot.write(self.m.root / "priority.bag", await read(self.m.session, 43706))
        bag = resources.bags(data)
        check(not bag["reserve"], "unexpected speed reserve")
        duel.report(
            "speed",
            a=bag["active"][0]["pvp_speed_total"],
            b=next(iter(teams.values()))["enemy"].target[0]["pvp_speed_total"],
        )
        bind(self.m.root, plans, teams)
        self.m.team = next(iter(teams.values()))["player"]

    async def restore(self, source):
        if not (source / "speed-start.json").exists():
            return
        check(not (await self.m.session.seat()).number, "still seated")
        bag = resources.bags(await read(self.m.session, 43706))
        if self.key in slots(bag):
            await self.marks(True)
            await self.set_outfit(OUTFIT)
            await self.recover()
            self.m.team = self.team
            check((await self.m.managed())["active"] == self.team.target, "speed team not restored")
        await self.check_marks()
        duel.report("marks_restored", pet=4697)
