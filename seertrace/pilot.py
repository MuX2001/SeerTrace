"""C1 preparation and independent, live, private-room observation."""

from datetime import datetime
from pathlib import Path

from . import exports, model, online, storage, trials
from .storage import check, digest
from .unity import Reader

SIDES = model.SIDES


def now():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def write(path, data):
    raw = data if isinstance(data, bytes) else (storage.encode(data) + "\n").encode()
    with path.open("xb") as stream:
        stream.write(raw)
    return raw


def bag(raw):
    """Read active slots only. Freeze all build bytes, never export instance numbers."""
    src = Reader(raw)
    count = src.word()
    check(2 <= count <= 6, "need a multi-pet team")
    team, instances = [], []
    for slot in range(1, count + 1):
        start = src.pos
        pet = src.word()
        src.take(32)  # Bag has a generation field absent from the battle roster.
        level = src.word()
        src.take(12)
        stats = src.words(7)
        src.take(28)
        moves = [src.words(2) for _ in range(5)]
        instances.append(src.word())
        src.take(12)
        marks = src.words(4)
        src.skip_array(24, 2)
        src.take(76)
        totals = [src.words(3) for _ in range(6)]
        current = src.words(3)
        check(
            pet and instances[-1] and level == 100 and stats[0] == stats[1] > 0,
            "active team needs full HP and level 100",
        )
        check(current[1] == totals[0][1] > 0, "incomplete starting PvP HP")
        active = [skill for skill, _ in moves if skill]
        check(active and len(set(active)) == len(active), "ambiguous skill list")
        build = {
            "slot": slot,
            "pet_sha256": digest(raw[start : src.pos]),
            "skill_slots": [list(move) for move in moves],
            "pp": {str(k): v for k, v in moves if k},
            "marks": list(marks),
            "bag": dict(zip(("hp", "max_hp", *model.STATS[:5]), stats, strict=True)),
            "pvp": dict(zip(("max_hp", *model.STATS[:5]), [x[1] for x in totals], strict=True)),
            "pvp_hp": current[1],
        }
        team.append({"pet_id": pet, "level": level, "skills": active, "build": build})
    check(len(set(instances)) == count and src.word() <= 6, "invalid active roster boundary")
    return team, instances


def history(raw, uid, peer):
    """Retain only listing fingerprints and entries between this pair."""
    records = exports.read_history(raw)
    rows = []
    for i, record in enumerate(records):
        if record["me"] == uid and record["foe"] == peer:
            name = record["video"]
            winner = record["winner"]
            rows.append(
                {
                    "index": i,
                    "key": digest(name) if name.strip() else None,
                    "mode": record["mode"],
                    "turns": record["totalTurn"],
                    "finish": record["finishTm"],
                    "result": "self" if winner == uid else "peer" if winner == peer else None,
                }
            )
    return {"rows": len(records), "sha256": digest(raw), "pair": rows}


async def listing(session):
    return history(await session.history(), session.uid, session.peer)


async def setup(session):
    raw = await session._request("active team", 43706)
    team, instances = bag(raw)
    simple = Reader(await session._request("outfit", 2051, online._words(session.uid)))
    details = Reader(await session._request("title", 2052, online._words(session.uid)))
    check(simple.word() == details.word() == session.uid, "own profile mismatch")
    simple.take(69)
    parts = [simple.words(2)[0] for _ in range(simple.count(8))]
    details.take(45)
    title = details.word()
    for pet in team:
        pet["build"]["outfit_parts"] = parts
    return {"team": team, "title_id": title}, instances, raw


def plan(study, setups, skills, switches, stop):
    sides = {}
    for side, skill, slot in zip(SIDES, skills, switches, strict=True):
        team = setups[side]["team"]
        check(team[0]["build"]["pp"].get(str(skill), 0) > 0, "starter lacks requested skill")
        check(2 <= slot <= len(team), "invalid switch slot")
        script = [
            {"turn": 1, "choice": {"action_type": "skill", "skill_id": skill}},
            {
                "turn": 2,
                "choice": {
                    "action_type": "switch",
                    "to_pet_id": team[slot - 1]["pet_id"],
                    "slot": slot,
                },
            },
        ]
        sides[side] = dict(setups[side], script=script)
    check(skills[0] != skills[1], "need distinct first moves")
    return {
        "schema": "seertrace.private-plan/v1",
        "experiment": study,
        "mode": "traditional-free-multi",
        "region": "CN",
        "client_version": "seertrace CN Unity room adapter v1",
        "split": "development",
        "first_host": "player",
        "repetitions": 2,
        "rules": [
            "Numbered room, no random match, no overrides. Verify both seats before start.",
            "Turn 1 is the paired order control. Attempt voluntary changes on turn 2.",
            "Record missing acknowledgements, forced replacements and interrupted choices separately.",
            "Keep builds fixed. No consumables, roster edits or equipment changes.",
            "Uncontrolled effects include passive abilities, RNG and server modifiers.",
            stop,
        ],
        "sides": sides,
    }


async def prepare(pair, root: Path, skills, switches, stop):
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    builds = {}
    server = await online.game_server()
    for side, a, b in zip(SIDES, (pair.host, pair.guest), (pair.guest, pair.host), strict=True):
        async with online.connect(a, b, server) as session:
            check(not (await session.seat()).number, "already seated")
            builds[side], _, raw = await setup(session)
            write(root / f"{side}.bag", raw)
            write(root / f"{side}.history.json", await listing(session))
    document = plan(root.name, builds, skills, switches, stop)
    raw = write(root / "plan.json", document)
    trials.plan(raw)
    for side in SIDES:
        for card in trials.schedule(raw, side):
            write(root / f"{card['trial']}-{side}.card.json", card)
    return digest(raw)
