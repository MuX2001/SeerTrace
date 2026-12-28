"""Read local, already downloaded Unity replay fragments. No network or client dependency."""

from struct import unpack_from

from .model import SIDES, STATS, event, keys, trajectory
from .storage import check, decode


class Reader:
    """Bounds-checked cursor on a single fragment or frame body."""

    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, n):
        start = self.pos
        check(0 <= n <= len(self.data) - start, f"truncated replay at byte {start}")
        self.pos += n
        return self.data[start : self.pos]

    def word(self, width=4):
        return int.from_bytes(self.take(width), "big")

    def words(self, n):
        return unpack_from(f">{n}I", self.take(4 * n))

    def count(self, size, width=4):
        n = self.word(width)
        check(n <= (len(self.data) - self.pos) // size, f"invalid count near byte {self.pos}")
        return n

    def skip_array(self, size, width=4):
        self.take(size * self.count(size, width))

    def done(self):
        check(self.pos == len(self.data), f"unparsed bytes at offset {self.pos}/{len(self.data)}")


def frames(blob):
    src = Reader(blob)
    src.take(4)
    while src.pos < len(blob):
        start = src.pos
        length = src.word()
        check(length >= 17 and src.word(1) == 1, f"unsupported frame at {start}")
        code = src.word()
        src.take(8)
        yield start, code, Reader(src.take(length - 17))


def _bench(src):
    for _ in range(src.count(25)):
        src.take(24)
        src.skip_array(3, 1)


def _signs(src):
    src.take(6)
    src.skip_array(3, 1)
    signs = []
    for _ in range(src.count(8)):
        packed, value = src.words(2)
        signs.append(
            {
                "id": packed & 65535,
                "lv": packed >> 16 & 255,
                "rounds": packed >> 24,
                "sp_value": value,
            }
        )
    return signs


def _skills(src):
    return [src.words(2) for _ in range(src.count(8))]


def _pp(moves):
    result = {}
    for skill, value in moves:
        if skill == 0 and value == 0:
            continue
        check(skill > 0 and str(skill) not in result, "ambiguous skill slots")
        result[str(skill)] = value
    return {"pp": result} if result else {}


def _stage_values(src, durations):
    statuses = [{"id": i, "turns": x} for i, x in enumerate(durations) if x]
    stages = {}
    for _ in range(src.count(12)):
        kind, index, value = src.words(3)
        check(kind == 1 and 1 <= index <= 6 and value <= 12, "unknown stage encoding")
        key = STATS[index - 1]
        check(key not in stages, "repeated stage")
        stages[key] = value - 6
    return {"statuses": statuses} | ({"stages": stages} if stages else {})


def _attack(src, tail_bytes):
    actor, skill, turn, instance, _misc, times, hurt, other, gain, hp, cap, _state, _status = (
        src.words(13)
    )
    moves = _skills(src)
    crit = src.word()
    # Special values separate the status vector from the sparse stage records here.
    size = src.count(1, 1)
    check(size == 45, "unknown attack status width")
    durations = src.take(size)
    src.skip_array(4)
    effects = _stage_values(src, durations)
    _level, _bits, priority = src.words(3)
    src.skip_array(4)
    _bench(src)
    src.take(16)
    src.skip_array(4)
    signs = _signs(src)
    src.take(20)
    src.skip_array(4)
    src.take(tail_bytes)
    fields = {
        "skill_id": skill,
        "atk_times": times,
        "hurt": hurt,
        "real_hurt": other,
        "gain_raw": gain,
        "crit": crit,
        "priority": priority,
        "hp": hp,
        "max_hp": cap,
    }
    # Do not turn a zero-cap block into an observed zero HP or use it to infer KO.
    check(0 <= hp <= cap and (cap or not moves), "unsupported HP block")
    state = {"phase": "settlement", **effects, "signs": signs, **_pp(moves)}
    if cap:
        state.update(hp=hp, max_hp=cap)
    return actor, instance, turn, fields, state


def _phase(src):
    actor, instance = src.words(2)
    src.take(8)
    check(src.word() == 45, "unknown phase status width")
    data = _stage_values(src, src.take(45))
    counts = []
    for _ in range(2):
        n = src.count(32)
        counts.append(n)
        for _ in range(n):
            src.take(28)
            src.skip_array(4)
    src.skip_array(8)
    return actor, instance, data | {"buff_counts": counts}


def _roster(src, *, sizes=(3, 6)):
    mode, fight_type = src.words(2)
    check((mode, fight_type) == (2, 0), "unsupported ready layout")
    sides, roster = {}, {}
    team_size = None
    for side in SIDES:
        actor = src.word()
        check(actor and actor not in sides, "duplicate or missing participant")
        sides[actor] = side
        src.take(20)
        src.skip_array(8)
        count = src.word()
        check(count in sizes and team_size in (None, count), "unsupported team sizes")
        team_size = count
        for slot in range(1, count + 1):
            pet = src.word()
            src.take(28)
            level = src.word()
            src.take(12)
            hp, cap, atk, defense, spa, spd, speed = src.words(7)
            src.take(28)
            moves = [src.words(2) for _ in range(5)]
            instance = src.word()
            src.take(24)
            src.skip_array(24, 2)
            src.take(160)
            check(instance and (actor, instance) not in roster, "duplicate or missing team key")
            roster[actor, instance] = {
                "slot": slot,
                "pet_id": pet,
                "level": level,
                "hp": hp,
                "max_hp": cap,
                "stats": {"atk": atk, "def": defense, "sp_atk": spa, "sp_def": spd, "spd": speed},
                **_pp(moves),
            }
        src.skip_array(8)
        src.take(4)
    return mode, fight_type, sides, roster


def _bp(blob, roster, sides):
    check(4 <= len(blob) <= 300 and len(blob) % 4 == 0, "unsupported draft length")
    words = unpack_from(f"<{len(blob) // 4}I", blob)
    check(words[0] in (1, 2, 9), "unsupported draft layout")
    small = words[0] == 9
    check(len(roster) == (6 if small else 12), "draft team size mismatch")
    seen = set()
    start = 1
    for _ in range(2):
        check(start + 4 <= len(words), "truncated draft header")
        actor, _, _, count = words[start : start + 4]
        check(actor in sides and actor not in seen, "unexpected draft side")
        check((5 if small else 12) <= count <= 12, "invalid draft pool size")
        seen.add(actor)
        end = start + 4 + 2 * count
        check(end + 9 <= len(words), "truncated draft pool or selection")
        pairs = words[start + 4 : end]
        pool = dict(zip(pairs[1::2], pairs[::2]))
        first = words[end : end + 3]
        selected = words[end + 3 : end + 9]
        if small:
            check(first[2] == 0 and selected[3:] == (0, 0, 0), "invalid 3v3 draft padding")
            first, selected = first[:2], selected[:3]
        refs = first + selected
        check(
            len(pool) == count
            and 0 not in pool
            and len(set(refs)) == len(refs)
            and set(refs) <= pool.keys(),
            "draft references do not resolve",
        )
        for slot, ref in enumerate(selected, 1):
            pet = roster.get((actor, ref))
            check(
                pet and pet["pet_id"] == pool[ref] and pet["slot"] == slot, "draft/roster mismatch"
            )
        data = {
            "pool": list(pool.values()),
            "first_two" if small else "first_three": [pool[x] for x in first],
            "selected": [pool[x] for x in selected],
        }
        yield event("draft", sides[actor], data, {"asset": "bp", "path": f"byte/{4 * start}"})
        start = end + 9
    check(start == len(words), "unexpected trailing draft data")


def _start(src):
    actor, pet = src.words(2)
    src.take(16)
    instance, hp, cap, _level = src.words(4)
    src.take(64)
    _bench(src)
    src.take(20)
    src.skip_array(4)
    src.take(12)
    signs = _signs(src)
    src.take(44)
    return actor, instance, pet, {"phase": "opening", "hp": hp, "max_hp": cap, "signs": signs}


def _change(src):
    actor, pet, instance = src.words(3)
    src.take(16)
    _level, hp, cap = src.words(3)
    moves = _skills(src)
    src.take(60)
    _bench(src)
    src.take(12)
    src.skip_array(4)
    src.take(24)
    signs = _signs(src)
    src.take(48)
    return actor, instance, pet, {"hp": hp, "max_hp": cap, "signs": signs, **_pp(moves)}


def _location(asset, offset, code, part=0):
    return {"asset": asset, "path": f"byte/{offset}/frame/{code}/part/{part}"}


def _parts(blobs):
    names = set(blobs) - {"bp", "index"}
    check(
        len(names) >= 2 and names == {str(i) for i in range(len(names))},
        "missing or non-contiguous replay parts",
    )
    check(len({blobs[k][:4] for k in names}) == 1, "inconsistent fragment prefixes")
    return len(names) - 1


def _layout(codes, i, last):
    if i == 0:
        check(codes == [2503, 2504, 2595], "unexpected opening sequence")
        return
    if i == last:
        check(codes[-1:] == [2596], "end marker missing, playback may be incomplete")
        before = codes[:-1]
    else:
        check(codes[-2:] == [2595, 2505], "missing round settlement")
        before = codes[:-2]
    while before:
        if before[:2] == [2595, 2407]:
            before = before[2:]
        elif before[0] == 2406:
            before = before[1:]
        else:
            raise ValueError("unexpected event before settlement or end marker")


class Battle:
    def __init__(self, tail_bytes):
        self.tail_bytes = tail_bytes
        self.active = {}
        self.turns = []
        self.opening = []
        self.last_phase = {}
        self.frames = 0

    def identity(self, actor, instance, pet=None):
        row = self.roster.get((actor, instance))
        check(row and (pet is None or pet == row["pet_id"]), "unresolved pet instance")
        return {"pet_id": row["pet_id"], "slot": row["slot"]}

    def phases(self, src, ref, i):
        number, count = src.words(2)
        check(1 <= count <= 14, "unexpected phase count")
        for j in range(count):
            code = src.word()
            check(number == i - int(code == 2001), "phase round differs from fragment")
            self.last_phase = {}
            for k in range(2):
                actor, instance, values = _phase(src)
                check(actor not in self.last_phase, "duplicate side in phase")
                identity = self.identity(actor, instance)
                self.last_phase[actor] = (instance, values)
                data = dict(identity, **values, stage_code=code, round=number)
                yield event("phase", self.sides[actor], data, ref(2 * j + k))

    def settle(self, src, ref, i):
        seen = set()
        snapshots = []
        for j in range(2):
            actor, instance, number, block, state = _attack(src, self.tail_bytes)
            check(number == i and actor not in seen, "inconsistent actor or round")
            seen.add(actor)
            identity = self.identity(actor, instance)
            check(self.active.get(actor) == instance, "attack from unexpected active slot")
            previous, phase = self.last_phase[actor]
            check(
                previous == instance
                and all(state.get(k) == phase.get(k) for k in ("stages", "statuses")),
                "phase and settlement observations differ",
            )
            yield event("attack_block", self.sides[actor], identity | block, ref(j))
            snapshots.append(event("snapshot", self.sides[actor], identity | state, ref(j)))
        yield from snapshots

    def read(self, blobs, i, last):
        asset = str(i)
        parts = list(frames(blobs[asset]))
        _layout([code for _, code, _ in parts], i, last)
        self.frames += len(parts)
        events = []
        for offset, code, src in parts:

            def ref(j=0, offset=offset, code=code):
                return _location(asset, offset, code, j)

            if code == 2503:
                sizes = (3, 6) if "bp" in blobs else (2, 3, 6)
                self.mode, self.fight_type, self.sides, self.roster = _roster(src, sizes=sizes)
                if "bp" in blobs:
                    events.extend(_bp(blobs["bp"], self.roster, self.sides))
                for j, ((actor, _), pet) in enumerate(self.roster.items()):
                    events.append(event("roster", self.sides[actor], pet, ref(j)))
            elif code == 2504:
                src.take(8)
                for j in range(2):
                    actor, instance, pet, opening = _start(src)
                    check(actor not in self.active, "duplicate starter")
                    identity = self.identity(actor, instance, pet)
                    self.active[actor] = instance
                    events.append(event("snapshot", self.sides[actor], identity | opening, ref(j)))
            elif code == 2595:
                events.extend(self.phases(src, ref, i))
            elif code == 2407:
                actor, instance, pet, arrival = _change(src)
                identity = self.identity(actor, instance, pet)
                self.active[actor] = instance
                # A change before a round need not be a voluntary action.
                events.append(event("change", self.sides[actor], identity | arrival, ref()))
            elif code == 2406:
                actor, item, hp, delta, number = src.words(5)
                check(actor in self.sides, "unresolved item side")
                events.append(
                    event(
                        "item_record",
                        self.sides[actor],
                        {"item_id": item, "hp_raw": hp, "delta_raw": delta, "round_raw": number},
                        ref(),
                    )
                )
            elif code == 2505:
                events.extend(self.settle(src, ref, i))
            elif code == 2596:
                actor, number = src.words(2)
                check(
                    number == last - 1 and (actor == 0 or actor in self.sides),
                    "unexpected terminal marker",
                )
                # A 49-round record contains a literal zero in the actor field.
                # It provides neither a participant identity nor a confirmed outcome.
                marker = {
                    "winner": None,
                    "marker_side": self.sides.get(actor),
                    "declared_rounds": number,
                }
                if actor == 0:
                    marker["marker_actor_raw"] = 0
                events.append(event("end", None, marker, ref()))
            src.done()
        if i == 0:
            self.opening = events
        elif i == last:
            self.turns[-1]["events"].extend(events)
        else:
            self.turns.append(
                {
                    "turn": i,
                    "server_round": i,
                    "order": "source",
                    "events": (self.opening if i == 1 else []) + events,
                }
            )


def _layout_size(blob):
    # Two measured block lengths. Select by exact consumption, never by date or draft tag.
    parts = list(frames(blob))
    check(parts, "empty first round")
    _, code, body = parts[-1]
    check(code == 2505, "missing first settlement")
    matches = []
    for size in (44, 48):
        src = Reader(body.data)
        try:
            a, b = _attack(src, size), _attack(src, size)
            src.done()
        except ValueError:
            continue
        if a[0] != b[0] and a[2] == b[2] == 1:
            matches.append(size)
    check(len(matches) == 1, "ambiguous or unsupported settlement layout")
    return matches[0]


def replay(blobs, sources):

    index = decode(blobs["index"])
    keys(index, ("day", "key"))
    last = _parts(blobs)
    ending = list(frames(blobs[str(last)]))
    check(ending and ending[-1][1] in (2505, 2596), "missing settlement or end")
    check(last > 1 or ending[-1][1] == 2505, "no settled rounds")
    partial = ending[-1][1] != 2596
    battle = Battle(_layout_size(blobs["1"]))
    for i in range(last + 1):
        try:
            battle.read(blobs, i, last + int(partial))
        except (KeyError, ValueError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else "unresolved participant"
            raise ValueError(f"fragment {i}: {reason}") from None
    yield trajectory(
        "unity",
        "unity_replay",
        sources,
        "unity/" + index["key"],
        battle.turns,
        source_date=index["day"],
        perspective="roster_order",
        fight_type=battle.fight_type,
        mode_code=battle.mode,
        frame_count=battle.frames,
        fragment=partial,
        attack_tail_bytes=battle.tail_bytes,
    )
