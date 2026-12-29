"""Read-only inputs for the public reports. Keep journal identities inside the reader."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from . import duel_evidence, duel_replay, duel_team, history, library, probes, unity
from .model import SIDES
from .resource_rules import EFFECTS, PUBLIC_RULES
from .storage import check, decode, digest, encode, lines, load, retrieve


def latest(workspace, suffix):
    root = workspace / "runs/seer-trace"
    return max(
        (d for d in root.glob(f"*_{suffix}") if (d / "summary.json").is_file()), default=None
    )


class Names:
    """Read only the pinned public species and skill tables, never account nicknames."""

    def __init__(self, workspace):
        self.root = workspace / "data/seer-jax"
        catalog = self._read("effects", EFFECTS)["catalog"]
        self.pets = self._read("catalog", catalog)["pets"]
        self.skills = None

    def _read(self, kind, sha):
        check(re.fullmatch("[0-9a-f]{64}", sha), "bad catalog reference")
        raw = (self.root / kind / f"{sha}.json").read_bytes()
        check(digest(raw) == sha, "catalog changed")
        return decode(raw)

    def pet(self, number):
        return self.pets.get(str(number), {}).get("name") or "精灵待核"

    def skill(self, number):
        if self.skills is None:
            self.skills = self._read("public-rules", PUBLIC_RULES)["skills"]
        return self.skills.get(str(number), {}).get("name") or "技能待核"


@dataclass(frozen=True)
class Replay:
    leads: tuple
    rounds: int
    changes: int
    winner: str | None


def history_sample(workspace, path):
    stats, catalog, traces = library.verified_snapshot(path, workspace / "data/seer-trace")
    # Keep reserved battles in collection totals, never select them for illustrations.
    reserved = set()
    for name in ("replay-split-v1.json", "replay-replication-v1.json"):
        split = workspace / "data/seer-jax" / name
        if split.exists():
            reserved.update(
                k for k, v in load(split)["groups"].items() if v["use"] != "development"
            )
    eligible = []
    counts = Counter()
    for entry, trace in zip(catalog, traces, strict=True):
        turns = trace["turns"]
        end = turns[-1]["events"][-1]
        check(
            trace["match_id"] == "unity/" + entry["key"]
            and not trace["context"]["fragment"]
            and end["kind"] == "end"
            and end["data"]["declared_rounds"] == entry["total_turn"] == len(turns),
            "incomplete replay",
        )
        winner = entry["winner_side"]
        marker = end["data"]["marker_side"]
        check(not (winner and marker and winner != marker), "conflicting winner")
        counts["confirmed"] += int(bool(winner and winner == marker))
        counts["parts"] += len(trace["sources"]) - 1  # Exclude the local grouping descriptor.
        events = Counter(e["kind"] for t in turns for e in t["events"])
        counts.update(events)
        if trace["match_id"] in reserved or trace["split"] not in ("development", "unsplit"):
            continue
        starters = {
            e["side"]: e["data"]["pet_id"]
            for e in turns[0]["events"]
            if e["kind"] == "snapshot" and e["data"]["phase"] == "opening"
        }
        leads = tuple(starters[s] for s in SIDES)
        eligible.append(Replay(leads, len(turns), events["change"], winner))
    # Five evenly spaced examples by length, not a win-rate sample.
    eligible.sort(key=lambda m: m.rounds)
    n = len(eligible)
    sample = eligible if n <= 5 else [eligible[i * (n - 1) // 4] for i in range(5)]
    return stats, counts, sample


@dataclass(frozen=True, repr=False)
class Game:
    group: str
    trial: int
    host: str
    lineup: dict
    turns: list
    winner: str | None
    parts: int


def _teams(row, first, lineup, plan):
    """Bind both live seats to the actual replay roster, including ordered PP slots."""
    _, cmd, reader = next(unity.frames(first))
    check(cmd == 2503, "missing roster")
    _, roster = duel_replay._roster(reader.data)
    teams = {}
    for side, uid in zip(SIDES, (row["me"], row["foe"]), strict=True):
        observed = [(key, p) for (owner, key), p in roster.items() if owner == uid]
        cards = plan["sides"][side]["team"]
        targets = []
        for (key, p), card, stored in zip(observed, cards, lineup[side], strict=True):
            skills = list(map(int, p["pp"]))
            check(
                p["pet_id"] == card["pet_id"]
                and skills == card["skills"]
                and stored == p | {"skills": skills, "soul": card["build"]["soul"]},
                "unbound lineup or skill order",
            )
            targets.append(
                {
                    "id": p["pet_id"],
                    "catchTime": key,
                    "pvp_curHp": p["hp"],
                    "pvp_speed_total": p["stats"]["spd"],
                    "skills": [{"id": int(k), "pp": v} for k, v in p["pp"].items()],
                }
            )
        teams[side] = duel_team.Team(side, targets, {}, {})
    return teams


class Duels:
    """Index one merged series. Rebuild only the games used by the requested view."""

    def __init__(self, workspace, path):
        self.workspace = workspace
        self.runs = workspace / "runs/seer-trace"
        raw = (path / "summary.json").read_bytes()
        summary = decode(raw)
        check(summary["schema"] == "seertrace.calibration-evidence/v1", "wrong evidence type")
        log = probes._checked(path, summary["files"], "turns.jsonl")
        self.hashes = {"summary.json": digest(raw), "turns.jsonl": digest(log)}
        self.sources = {(s["group"], s["trial"]): s for s in summary["sources"]}
        self.turns = defaultdict(list)
        for _, t in lines(log):
            self.turns[t["group"], t["trial"]].append(t)
        check(
            len(self.sources)
            == len(summary["sources"])
            == summary["matches"]
            == len({s["replay"]["match_id"] for s in self.sources.values()})
            and self.sources.keys() == self.turns.keys()
            and Counter(g for g, _ in self.sources) == summary["groups"]
            and sum(map(len, self.turns.values())) == summary["turns"],
            "missing or duplicate games",
        )
        for key, src in self.sources.items():
            check(
                src["turns"] == src["replay"]["rounds"] > 0
                and [r["turn"] for r in self.turns[key]] == list(range(1, src["turns"] + 1)),
                "incomplete turn series",
            )

    def game(self, group, trial):
        game, _ = self._verify(group, trial)
        return game

    def _verify(self, group, trial):
        src = self.sources[group, trial]
        check(
            re.fullmatch(r"[A-Z][0-9]", group)
            and re.fullmatch(r"[0-9_-]+_(duel|calibration)", src["run"])
            and re.fullmatch(rf"[0-9]{{2}}-{group}-{trial}", src["match"]),
            "invalid trial locator",
        )
        root = self.runs / src["run"]
        folder = root / src["match"]
        raw = (root / f"{group}.json").read_bytes()
        check(digest(raw) == src["sources"]["plan"], "changed experiment plan")
        plan = decode(raw)
        check(plan["mode"] == "traditional-free-multi" and plan["region"] == "CN", "wrong mode")
        if group in ("P0", "P1"):
            review = latest(self.workspace, "duel_review")
            check(review, "missing pilot review")
            matches = load(review / "summary.json")["matches"]
            replay = review / "replay"
            pair = max(
                self.runs / s["run"] for (g, _), s in self.sources.items() if g in ("P0", "P1")
            )
            check(pair.parent == self.runs, "bad pilot folder")
        else:
            replay = root / "replay"
            matches = load(replay / "verification.json")["matches"]
            pair = folder
        (match,) = [m for m in matches if m["match"] == folder.name and m["folder"] == root.name]
        check(
            match["sources"] == src["sources"]
            and match["window"][0]["creator"] == src["host"]
            and match["history"]["mode"] == 6,
            "unlinked match",
        )
        (row,) = duel_replay.paired_rows(pair, [match])
        receipts = history._journal(replay / "parts.jsonl")
        objects = self.workspace / "data/seer-trace/objects"
        blobs = {
            k: retrieve(objects, receipts[match["history"]["key"], k]) for k in history._parts(row)
        }
        blobs["index"] = encode(history._target(row, private_pair=True)).encode()
        _, comparison = duel_replay.validate_match(row, match, folder, blobs)
        check(comparison == src["replay"], "changed replay")
        teams = _teams(row, blobs["0"], src["lineup"], plan)
        turns = list(duel_evidence.parse(folder, teams))
        for t, observed in zip(self.turns[group, trial], turns, strict=True):
            check(
                t["host"] == src["host"] and all(t[k] == v for k, v in observed.items()),
                "different turn in journals",
            )
            observed["window"] = t["window"]
        ending = load(folder / "end.json")
        check(ending == match["ending"] | {"settlements": len(turns)}, "different ending")
        game = Game(
            group, trial, src["host"], src["lineup"], turns, ending["winner"], comparison["parts"]
        )
        return game, {s: teams[s].keys for s in SIDES}

    def entry_study(self):
        """Require all scheduled first turns. Compare like-for-like before pooling."""
        games, instances = {}, {}
        for group in ("K3", "K4", "K0"):
            ids = sorted(n for g, n in self.sources if g == group)
            check(ids == [1, 2, 3, 4], "incomplete entry study")
            games[group] = []
            for n in ids:
                game, instances[group, n] = self._verify(group, n)
                games[group].append(game)
        control = games["K3"][0].lineup
        identities = instances["K3", 1]
        lead, pet = control["player"]
        foe = control["enemy"][0]
        check(
            (lead["pet_id"], pet["pet_id"], foe["pet_id"]) == (12, 4853, 3432)
            and (pet["soul"], foe["soul"]) == (2038, 2150)
            and pet["skills"][:2] == [29215, 29216],
            "wrong entry configuration",
        )
        for g, group in games.items():
            expected = control["player"]
            order = identities["player"]
            if g == "K4":
                skills = pet["skills"]
                expected = [lead, pet | {"skills": skills[:2][::-1] + skills[2:]}]
            if g == "K0":
                expected = [pet | {"slot": 1}, lead | {"slot": 2}]
                order = order[::-1]
            for game in group:
                t = game.turns[0]
                check(
                    instances[g, game.trial] == identities | {"player": order}
                    and game.lineup == control | {"player": expected}
                    and game.host == SIDES[(game.trial - 1) % 2]
                    and t["window"]
                    and t["submitted"]
                    == {"enemy": 29465, "player": 29215 if g == "K0" else {"slot": 2}}
                    and (
                        not t["changes"]
                        if g == "K0"
                        else t["changes"]["player"]["reason"] == "voluntary"
                    ),
                    "uncontrolled entry comparison",
                )
        return games

    def reference(self, path=None):
        """Use a saved Fight Lab comparison only for the identical delivered evidence."""
        manifests = set()
        for manifest in (self.workspace / "data/seer-jax").glob(
            "*_seertrace-sysid-*/manifest.json"
        ):
            raw = manifest.read_bytes()
            record = decode(raw)
            if (
                record["schema"] == "seertrace.sysid-delivery/v1"
                and self.hashes.items() <= record["sha256"].items()
            ):
                manifests.add(digest(raw))
        candidates = (
            [path] if path else sorted((self.workspace / "runs/seer-jax").glob("*_sysid-*/archive"))
        )
        for root in reversed(candidates):
            hashes = load(root / "sha256.json")
            report = decode(probes._checked(root, hashes, "summary.json"))
            if report["manifest_sha256"] not in manifests:
                continue
            check(report["schema"] == "seerjax.sysid-check/v1", "wrong comparison")
            ref = report["reference"]
            count = len(ref["challengers"]) * len(ref["seeds"])
            fields = {}
            for _, r in lines(probes._checked(root, hashes, "reference.jsonl")):
                if r["arm"] == "native" and r["turn"] == 1 and r["group"] in ("K3", "K4"):
                    key = r["group"], r["trial"], r["field"]
                    check(key not in fields, "duplicate prediction")
                    fields[key] = r
            return fields, count
        check(not path, "comparison not linked to this delivery")
        return None
