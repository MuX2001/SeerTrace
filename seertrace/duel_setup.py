"""Reversible lineup changes for the audited calibration groups."""

import asyncio
from dataclasses import replace

from . import duel, duel_team, online, resources
from .chenxi import BROTHERS
from .duel_team import DELAY, read, slots
from .storage import check


class Setup(duel_team.Lineup):
    STORED = frozenset({4951, 4439, 4685})

    def __init__(self, session, base, original, root, extras):
        super().__init__(session, base, original, root)
        self.base = base
        self.backup = original
        self.extras = extras
        self.allowed.update(extras)
        self.root = root

    async def favorites(self):
        return {k: pid for pid, _, k in resources.table(2361, await read(self.session, 2361))}

    async def check_storage(self):
        remaining = {k for k, p in self.extras.items() if p["id"] in self.STORED}
        if not remaining:
            return
        for start in range(0, 30000, resources.PAGE):
            raw = await read(self.session, 45543, start, start + resources.PAGE - 1)
            rows = resources.table(45543, raw)
            for pid, key, position, level in rows:
                if key in remaining:
                    check(
                        position == 0 and level == 100 and pid == self.extras[key]["id"],
                        "unexpected storage location",
                    )
                    remaining.remove(key)
            if not remaining or len(rows) < resources.PAGE:
                break
            await asyncio.sleep(DELAY)
        check(not remaining, "missing stored pet")

    async def preflight(self):
        if not self.extras:
            return
        await self.check_storage()
        favorites = await self.favorites()
        for key, p in self.extras.items():
            if p["id"] not in self.STORED:
                check(favorites.get(key) == p["id"], "handoff pet no longer in favorites")
            raw = await read(self.session, 2301, key)
            observed, stop = resources.pet(raw)
            check(stop == len(raw) and observed == p, "changed favorite build")

    async def restore_favorites(self):
        if not self.extras:
            return
        await self.check_storage()
        favorites = await self.favorites()
        for key, p in self.extras.items():
            if p["id"] not in self.STORED:
                if key not in favorites:
                    await self.move(2362, key)
                    favorites = await self.favorites()
                check(favorites.get(key) == p["id"], "favorite not restored")
            raw = await read(self.session, 2301, key)
            observed, stop = resources.pet(raw)
            check(stop == len(raw) and observed == p, "stored favorite build differs")

    async def move(self, cmd, key, *params):
        await asyncio.sleep(DELAY)
        if self.session.problem:
            raise online.RoomError(self.session.problem)
        self.session._send(cmd, online._words(key, *params))
        await self.session._writer.drain()
        await asyncio.sleep(DELAY)

    async def set_reserve(self, count=None):
        """Vary only the brothers in the non-playing bag. Reinsert in original order."""
        backup = self.backup["reserve"]
        brothers = [p for p in backup if p["id"] in BROTHERS]
        if count is None:
            count = len(brothers)
        check(0 <= count <= len(brothers), "reserve combination unavailable")
        wanted = [p for p in backup if p not in brothers[count:]]
        bag = resources.bags(await read(self.session, 43706))
        active, cur = bag["active"], bag["reserve"]
        check(
            set(slots(bag)) <= self.allowed and all(p in backup for p in cur),
            "unexpected bag while managing reserve",
        )
        if cur != wanted:
            # Deposits preserve the relative order of the remaining pets.
            keep = [p for p in cur if p in wanted]
            while keep and keep != wanted[: len(keep)]:
                keep.pop()
            for p in reversed(cur.copy()):
                if p not in keep:
                    await self.move(2304, p["catchTime"], 3)
                    cur.remove(p)
                    check(
                        resources.bags(await read(self.session, 43706))
                        == {"active": active, "reserve": cur},
                        "reserve deposit not confirmed",
                    )
            for p in wanted[len(cur) :]:
                await self.move(2304, p["catchTime"], 2)
                cur.append(p)
                check(
                    resources.bags(await read(self.session, 43706))
                    == {"active": active, "reserve": cur},
                    "reserve withdrawal not confirmed",
                )
        self.original = self.backup | {"reserve": wanted}
        return [p["id"] for p in wanted]

    async def reorder(self, current, desired):
        key = current["catchTime"]
        ids = [m["id"] for m in desired["skills"]]
        if current["id"] == 4872 and {m["id"] for m in current["skills"]} != set(ids):
            current = await self.exchange(current, desired)
            if current == desired:
                return
        check(
            key in self.extras
            and key == desired["catchTime"]
            and sorted(ids[:4]) == sorted(m["id"] for m in current["skills"][:4])
            and ids[4] == current["skills"][4]["id"]
            and current | {"skills": desired["skills"]} == desired,
            "invalid slot permutation",
        )
        await self.move(2328, key, *ids[:4])
        bag = await self.current()
        check(desired in bag["active"], "sort order was not applied")
        duel.report("order_verified", pet=desired["id"], skills=ids)

    @staticmethod
    def form_slots(p, ids):
        pp = {m["id"]: m["pp"] for m in p["skills"]}
        pp.update({29267: 1, 29268: 1})
        check(
            p["id"] == 4872
            and len(ids) == 5
            and ids[-1] == 38275
            and {29269, 29270, 38274, 38275} < set(ids) <= set(pp),
            "unrecognized form slots",
        )
        return p | {"skills": [{"id": i, "pp": pp[i]} for i in ids]}

    async def exchange(self, current, desired):
        key = current["catchTime"]
        p = self.extras[key]
        old, new = ([m["id"] for m in pet["skills"]] for pet in (current, desired))
        check(
            current == self.form_slots(p, old) and desired == self.form_slots(p, new),
            "unexpected form build",
        )
        (outgoing,) = set(old) - set(new)
        (incoming,) = set(new) - set(old)
        # Ordinary level-up moves. The separate list of additional skills
        # (2336) doesn't contain these. Never learn, unlock or change the fifth.
        check(p["level"] == 100 and (outgoing == 38273 or incoming == 38273), "invalid form change")
        await self.move(2312, key, 1, 1, outgoing, incoming)
        bag = await self.current()
        (observed,) = [v for v in bag["active"] if v["catchTime"] == key]
        check(
            observed == self.form_slots(p, [incoming if i == outgoing else i for i in old]),
            "equipped move was not confirmed",
        )
        duel.report("equipped", pet=4872, skill=incoming, previous=outgoing)
        return observed

    async def normalize(self):
        """Undo any verified slot permutation before depositing a favorite."""
        bag = await self.current()
        targets = {p["catchTime"]: p for p in self.base.target} | self.extras
        if not all(k in targets for k in slots(bag)):
            return
        unsorted, original = [], []
        for cur in bag["active"]:
            p = targets[cur["catchTime"]]
            allowed = {x["id"]: x for x in p["skills"]}
            ids = [v["id"] for v in cur["skills"]]
            if p["id"] == 4872:
                unsorted.append(self.form_slots(p, ids))
                original.append(p)
                continue
            check(sorted(ids) == sorted(x["id"] for x in p["skills"]), "skill set changed")
            unsorted.append(p | {"skills": [allowed[k] for k in ids]})
            original.append(p)
        self.team = replace(self.base, target=unsorted)
        await self.ensure_full()
        for a, b in zip(unsorted, original, strict=True):
            if a != b:
                await self.reorder(a, b)
        self.team = replace(self.base, target=original)

    async def select(self, team):
        if team != self.team:
            await self.normalize()
            wanted = [self.extras.get(p["catchTime"], p) for p in team.target]
            self.team = replace(team, target=wanted)
            await self.arrange()
            for a, b in zip(wanted, team.target, strict=True):
                if a != b:
                    await self.reorder(a, b)
            self.team = team
        await self.arrange()

    async def reset(self, side):
        check(not (await self.session.seat()).number, "still seated")
        await self.set_reserve()
        await self.normalize()
        await duel.restore(self, side, self.root)
        await self.restore_favorites()
        if not (self.base.alias == "BETA" and (self.root / "speed-start.json").exists()):
            await duel_team.profile(self.session, self.base)
        duel.report("setup_restored", side=side, verified_extras=len(self.extras))
