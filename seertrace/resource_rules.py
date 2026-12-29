"""Pinned public tables used by the private inventory audit."""

import re
from pathlib import Path

from .resources import REFS
from .storage import check, decode, digest, encode

DATA = Path.home() / "workspace/data"
LAB = REFS / "seer-fight-lab-master(1)/seer-fight-lab-master/docs"
PUBLIC = DATA / "seer-trace/reference"
SOUL_VERSION = "f8be40e4"
TYPE_VERSION = "8bc73534"
PUBLIC_RULES = "b13ba045ad901d071b3bbc27daa0e8050a48a4210483686c507b5dad8fb90f05"
EFFECTS = "27a6aaf0d1e749622e1f97eeaf27e0f17e9799bbb7a5c213a0e8c3c1517245ae"


def supplement():
    """Optional public-only download. No reference to account or inventory files."""
    import sys
    import time

    sys.path.insert(0, str(REFS.parents[1] / "seer-jax"))
    from seerjax.catalog import BASE, collect, fetch

    def read(resource, offset):
        time.sleep(0.15)
        return fetch(resource, offset)

    rev, souls = collect("soulmark", read)
    check(rev == SOUL_VERSION, "changed soul revision")
    version, types = collect("skill_effect_type", read)
    check(version == TYPE_VERSION, "changed effect revision")
    data = {
        "source": BASE,
        "soulmark": rev,
        "skill_effect_type": version,
        "bindings": {
            str(k): {
                "hash": v["hash"],
                "effect": v["effect"]["effect"]["id"],
                "args": v["effect"]["effect_args"],
            }
            for k, v in souls.items()
            if v["effect"]
        },
        "texts": {
            str(k): {field: v[field] for field in ("hash", "args_num", "info")}
            for k, v in types.items()
        },
    }
    raw = encode(data).encode()
    PUBLIC.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = PUBLIC / (digest(raw) + ".json")
    if path.exists():
        check(path.read_bytes() == raw, "changed supplement")
    else:
        with path.open("xb") as stream:
            stream.write(raw)
    print(path, len(data["bindings"]), len(data["texts"]))


class Rules:
    """Read exact files, without resolving 'latest' or querying a live catalog."""

    def __init__(self):
        self.sources = {}

        def load(file, sha):
            raw = file.read_bytes()
            check(digest(raw) == sha, f"unexpected version of {file.name}")
            self.sources[file.name] = sha
            return decode(raw)

        def snapshot(kind, sha):
            return load(DATA / "seer-jax" / kind / f"{sha}.json", sha)

        subset = snapshot("effects", EFFECTS)
        self.configured = subset["pets"]
        self.pets = snapshot("catalog", subset["catalog"])["pets"]
        self.public = snapshot("public-rules", PUBLIC_RULES)
        souls = snapshot(
            "public-rules", "1e5ac2d64eb272862c0b596ba7e2d0001d2d7b64097b20b75d6a9c0f3ac6c10b"
        )
        sha = "025ce675df9d2e2ae089131b893eb5b1275f0cec229363024547f01a8b72489b"
        extra = load(PUBLIC / f"{sha}.json", sha)
        check(extra["soulmark"] == souls["revision"] == SOUL_VERSION, "mixed soul revisions")
        check(
            extra["skill_effect_type"]
            == self.public["versions"]["skill_effect_type"]
            == TYPE_VERSION,
            "mixed effect revisions",
        )
        self.texts = extra["texts"]
        check(
            {i: r["args_num"] for i, r in self.texts.items()} == self.public["widths"],
            "mixed effect widths",
        )
        self.bindings = extra["bindings"]
        self.icons = {(pid, r["Id"]): r for r in souls["icons"] for pid in r["petId"]}
        for (_, mid), icon in self.icons.items():
            if str(mid) in self.bindings:
                check(self.bindings[str(mid)]["hash"] == icon["hash"], "mixed soul binding")
        for mid, row in subset["souls"].items():
            link = self.bindings[mid]
            check(
                (link["effect"], link["args"]) == (row["eid"], row["args"]),
                "conflicting soul binding",
            )
        limits = load(
            LAB / "skill-limitations.json",
            "9dc3c0c3423fd8f45f2b9b85d30ac4d65a8eb0b644824caf84bf8ed9729923ad",
        )
        self.limits = {}
        for span, entries in limits["ranges"].items():
            for skill, gaps, *notes in entries:
                self.limits.setdefault(skill, {})[span] = {
                    "effect_ids": gaps,
                    "notes": notes[0] if notes else [],
                }
        coverage = load(
            LAB / "soul-coverage.json",
            "3070896a6cfa0aa572e19353c8307a807d160b636706d24e5a9b062317e7bcfd",
        )
        self.soul_rules = {}
        for scope in ("supported", "model"):
            for r in coverage[scope]:
                pair = (r["monsterId"], int(r["id"].removeprefix("effectIcon:")))
                check(pair not in self.soul_rules, "overlapping soul rule labels")
                self.soul_rules[pair] = {"rule": scope, "details": r}
        self.items = load(
            REFS / "PySeer-main/data/item_names.json",
            "44d54e2dacf25f29314178752eb1b1ff249872f70dae57e53a53b0d5890f1579",
        )
        labels = load(
            REFS / "PySeer-main/data/pet_attr.json",
            "a77936f2c745c5ffb7693e9a35e79470120761323e5064fa1ac52c4fa35d78a6",
        )
        # The older label file omits some species. Build names using the pinned
        # type combinations and cross-check every label available in both files.
        types = {r["id"]: r["en"] for r in self.public["types"]}
        single = {
            types[p["type"]][0]: labels[i]
            for i, p in self.pets.items()
            if i in labels and len(types[p["type"]]) == 1
        }
        self.attributes = {
            i: " ".join(single[k] for k in types[p["type"]]) for i, p in self.pets.items()
        }
        check(
            all(self.attributes[i] == labels[i] for i in labels.keys() & self.pets.keys()),
            "inconsistent element labels",
        )
        # Read literal labels only. No Go client, Lua or UI is started.
        file = REFS / "Suffocat-main/internal/protocol/schema/const.go"
        raw = file.read_bytes()
        check(
            digest(raw) == "9693c2c6e74abfdc2447a4717f57d4b050b261e4fbbd05ecd5dfff2dce9482d7",
            "unexpected label table revision",
        )
        self.sources[file.name] = digest(raw)
        stones, rest = raw.decode().split("var NatureList")
        natures, traits = rest.split("var EffectMap")
        self.natures = dict(enumerate(re.findall(r'"([^"]+)"', natures)))
        self.stones = {
            int(i) - 100000: name
            for i, name in re.findall(r'ID:\s+(\d+),\s+Name:\s+"([^"]+)"', stones)
        }
        check(len(self.stones) == 105 and len(self.natures) == 25, "bad labels")
        self.traits = {
            (int(eid), params): name
            for eid, entries in re.findall(r"(\d+):\s*\{([^}]+)\}", traits)
            for params, name in re.findall(r'"([\d ]+)":\s*"([^"]+)"', entries)
        }

    def trait(self, ef):
        args = list(ef["a"])
        while len(args) > 2 and not args[-1]:
            args.pop()
        return self.traits.get((ef["effectID"], " ".join(map(str, args))))

    def skill(self, sid):
        row = self.public["skills"].get(str(sid), {"id": sid, "unsupported": "missing_id"})
        # Live stone IDs use a separate namespace (Fight Lab, equipment/move-stones).
        # Keep their effects out of the ordinary public skill table.
        category, remainder = divmod(sid, 100000)
        effect, stone = divmod(remainder, 1000)
        if category in (1, 2) and stone in self.stones and effect <= 7 and "unsupported" in row:
            row = {
                **row,
                "name": self.stones[stone],
                "stone": {"category": category, "stone": stone, "slot": effect or 1},
            }
        bad = [
            eid
            for eid, args in row.get("effects", [])
            if len(args) != self.public["widths"].get(str(eid))
        ]
        return {**row, "bad_width": bad, "limitations": self.limits.get(sid, {})}

    def souls(self, data):
        pid = data["id"]
        options = set(self.pets.get(str(pid), {}).get("soulmarks", []))
        result = []
        for index, ef in enumerate(data["effects"]):
            if ef["status"] != 5:
                continue
            candidates, matched, unspecified = [], [], []
            for mid in sorted(options):
                link = self.bindings.get(str(mid))
                if (pid, mid) not in self.icons or not link or link["effect"] != ef["effectID"]:
                    continue
                candidates.append(mid)
                args = link["args"]
                if args is None:
                    unspecified.append(mid)
                elif args + [0] * (8 - len(args)) == ef["a"]:
                    matched.append(mid)
            mid = None
            if len(matched) == 1 and not unspecified:
                mid, status = matched[0], "exact"
            elif len(candidates) == 1 and unspecified:
                mid, status = candidates[0], "arguments_unknown"
            elif matched or unspecified:
                status = "ambiguous"
            elif candidates:
                status = "arguments_differ"
            else:
                status = "no_binding"
            rule = self.soul_rules.get((pid, mid), {}).get("rule") if mid else None
            result.append(
                {
                    "index": index,
                    "effect": ef["effectID"],
                    "args": ef["a"],
                    "candidates": candidates,
                    "match": status,
                    "soul_id": mid,
                    "rule": (rule or "unclassified") if mid else None,
                }
            )
        return result
