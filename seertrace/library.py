"""Combine verified account histories into a private, deduplicated replay library."""

import csv
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from . import accounts, collect, exports, history, online, pipeline, storage
from .storage import check, decode, digest, encode, retrieve


def _discover(root, aliases):
    """Only use finished replay collections, never list-only or interrupted captures."""
    runs = defaultdict(list)
    for path in sorted(root.glob("*-history")):
        if not (path / "summary.json").is_file() or not (path / "query.json").is_file():
            continue
        query = decode((path / "query.json").read_bytes())
        if query["account"] in aliases and not query.get("list_only"):
            runs[query["account"]].append(path)
    return runs


def _sources(runs):
    # Each source points to the archived listing descriptor and transfer receipts.
    sources = {}
    for alias, paths in runs.items():
        for path in paths:
            query = (path / "query.json").read_bytes()
            record = {
                "account": alias,
                "requested_at": decode(query)["requested_at"],
                "query": digest(query),
                "parts": digest((path / "parts.jsonl").read_bytes()),
            }
            check(
                sources.setdefault(record["query"], record) == record,
                "conflicting receipts for the same query",
            )
    return sorted(sources.values(), key=lambda r: (r["requested_at"], r["query"]))


def _observations(source, data, owners):
    """Recheck the archived listing, every referenced part and both participant bindings."""
    vault = data / "manifests"
    alias = source["account"]
    query = decode(retrieve(vault, source["query"]))
    check(
        re.fullmatch(accounts._ALIAS, alias)
        and alias == query["account"]
        and query["requested_at"] == source["requested_at"]
        and query["command"] == 41313
        and not query.get("list_only"),
        "invalid history source",
    )
    raw = retrieve(data / "objects", query["history_sha256"])
    rows = exports.read_history(raw)
    for row in rows:
        check(owners.setdefault(alias, row["me"]) == row["me"], "account alias changed owner")
    check(len(set(owners.values())) == len(owners), "multiple aliases for one account")
    (listing,) = pipeline.ingest("cn-history", {"input": raw})
    parts = history.receipts(retrieve(vault, source["parts"]))
    results, index = history.reconcile(rows, parts, data / "objects")
    groups = {item["key"]: item for item in index}
    for entry, result in zip(listing["entries"], results, strict=True):
        yield entry, result, groups.get(result.get("key"))


def _add(matches, keys, source, entry, result, group):
    # A dated local descriptor is not a replay part. Include every actual part
    # with its role so that rearrangements and replacements are distinguishable.
    parts = {k: v for k, v in group["sources"].items() if k != "index"}
    fingerprint = digest(encode(parts).encode())
    key = group["key"]
    check(keys.setdefault(key, fingerprint) == fingerprint, "different replay bytes for one key")
    meta = {k: entry[k] for k in ("mode_code", "finish_tm_raw", "total_turn")}
    if fingerprint not in matches:
        matches[fingerprint] = (
            {
                "key": key,
                "content_sha256": fingerprint,
                **meta,
                "winner_side": None,
                "accounts": {},
            },
            group,
        )
    match, _ = matches[fingerprint]
    check(all(match[k] == v for k, v in meta.items()), "inconsistent metadata for one replay")
    side = result["local_side"]
    if entry["result"]:
        winner = side if entry["result"] == "win" else ("enemy" if side == "player" else "player")
        check(match["winner_side"] in (None, winner), "conflicting winners for one replay")
        match["winner_side"] = winner
    alias = source["account"]
    view = match["accounts"].setdefault(alias, {"local_side": side, "entry": entry, "seen": []})
    # A row can move in the next list. Compare the actual fields, not its list offset.
    check(
        view["local_side"] == side
        and all(
            view["entry"][k] == v
            for k, v in entry.items()
            if k not in ("path", "video_name_sha256", "name_occurrences")
        ),
        "inconsistent account view for one replay",
    )
    view["seen"].append({"query": source["query"], "row": result["row"], "key": key})


def aggregate(sources, data):
    matches, keys, owners, skipped = {}, {}, {}, []
    check(
        sources and len({r["query"] for r in sources}) == len(sources),
        "expected distinct history queries",
    )
    for source in sources:
        for entry, result, group in _observations(source, data, owners):
            if result["status"] != "verified":
                skipped.append({"account": source["account"], "query": source["query"], **result})
                continue
            _add(matches, keys, source, entry, result, group)
    ordered = sorted(matches.values(), key=lambda pair: (pair[0]["finish_tm_raw"], pair[0]["key"]))
    catalog = [match for match, _ in ordered]
    index = [group for _, group in ordered]
    stats = {s["account"]: Counter() for s in sources}
    observations = 0
    for match in catalog:
        for alias, view in match["accounts"].items():
            observations += len(view["seen"])
            stats[alias]["matches"] += 1
            stats[alias]["turns"] += match["total_turn"]
            stats[alias][view["entry"]["result"] or "unknown"] += 1
    views = sum(len(m["accounts"]) for m in catalog)
    report = {
        "queries": len(sources),
        "accounts": stats,
        "verified_rows": observations,
        "repeated_account_rows": observations - views,
        "account_views": views,
        "shared_matches": sum(len(m["accounts"]) > 1 for m in catalog),
        "unique_matches": len(catalog),
        "unique_turns": sum(m["total_turn"] for m in catalog),
        "excluded_rows": len(skipped),
    }
    return catalog, index, skipped, report


def _tables(out, catalog):
    entries, results = [], []
    with (out / "history.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "结束时间（北京时间）",
                "模式码",
                "回合数",
                "账号",
                "第一方账号",
                "第二方账号",
                "胜者",
                "第一方上场",
                "第二方上场",
                "回放索引",
            ]
        )
        for match in reversed(catalog):
            sides, picks = {}, {}
            for alias, view in sorted(match["accounts"].items()):
                side = view["local_side"]
                sides[side] = alias
                entry = view["entry"]
                for party in ("player", "enemy"):
                    field = "mePickInfos" if party == side else "foePickInfos"
                    picks[party] = " ".join(map(str, entry[field][::2]))
                entries.append(entry)
                results.append(
                    {
                        "account": alias,
                        "local_side": side,
                        "row": view["seen"][0]["row"],
                        "observations": len(view["seen"]),
                        "status": "verified",
                        "key": match["key"],
                    }
                )
            finish = datetime.fromtimestamp(match["finish_tm_raw"], history._CN)
            winner = {"player": "第一方", "enemy": "第二方", None: "未判定"}[match["winner_side"]]
            writer.writerow(
                [
                    finish.strftime("%Y-%m-%d %H:%M:%S"),
                    match["mode_code"],
                    match["total_turn"],
                    " / ".join(sorted(match["accounts"])),
                    sides.get("player"),
                    sides.get("enemy"),
                    winner,
                    picks["player"],
                    picks["enemy"],
                    match["key"],
                ]
            )
    history._table(out, entries, results, by_account=True)


def verified_snapshot(out, data):
    """Return the catalog and trajectories rebuilt from the same verified inputs."""
    raw = (out / "sources.jsonl").read_bytes()
    retrieve(data / "manifests", digest(raw))
    catalog, index, skipped, report = aggregate([r for _, r in storage.lines(raw)], data)
    for name, rows in (("catalog", catalog), ("cache-index", index), ("excluded", skipped)):
        check(history._read_lines(out / f"{name}.jsonl") == rows, f"library {name} changed")
    traces = pipeline.from_index(index, data / "objects") if index else []
    check(history._read_lines(out / "trajectories.jsonl") == traces, "library trajectories changed")
    check(
        decode((out / "summary.json").read_bytes())["library"] == report, "library counts changed"
    )
    scratch = data.parents[1] / "scratch"
    scratch.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=scratch) as temp:
        _tables(Path(temp), catalog)
        for name in ("history.csv", "accounts.csv"):
            check(
                (out / name).read_bytes() == (Path(temp) / name).read_bytes(),
                "library table changed",
            )
    return report, catalog, traces


def verify(out, data):
    return verified_snapshot(out, data)[0]


def build(workspace, runs):
    sources = _sources(runs)
    data = workspace / "data/seer-trace"
    raw = "".join(encode(row) + "\n" for row in sources).encode()
    # Identical archive inputs always resolve to the same private snapshot.
    stamp = datetime.fromisoformat(sources[-1]["requested_at"]).strftime("%Y-%m-%d_%H%M%S")
    out = workspace / "runs/seer-trace" / f"{stamp}_{digest(raw)[:16]}_library"
    if (out / "summary.json").is_file():
        check(raw == (out / "sources.jsonl").read_bytes(), "library inputs changed")
        return out, verify(out, data)
    catalog, index, skipped, report = aggregate(sources, data)
    # A killed process must not leave the deterministic snapshot path half built.
    with TemporaryDirectory(dir=out.parent, prefix=".library-") as temp:
        staging = Path(temp) / "snapshot"
        staging.mkdir(mode=0o700)
        collect._jsonl(staging / "sources.jsonl", sources)
        collect._jsonl(staging / "catalog.jsonl", catalog)
        collect._jsonl(staging / "excluded.jsonl", skipped)
        _tables(staging, catalog)
        storage.archive(
            data / "manifests",
            {"sources": raw, "catalog": (staging / "catalog.jsonl").read_bytes()},
        )
        collect.write_collection(index, data, staging, datetime.now().astimezone(), library=report)
        staging.rename(out)
    return out, report


def add_parser(commands):
    parser = commands.add_parser("library", help=__doc__, description=__doc__)
    parser.add_argument("accounts", type=str.upper, nargs="*", metavar="ALIAS")
    parser.add_argument("--workspace", type=Path, default=Path.home() / "workspace")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--execute", action="store_true", help="refresh selected accounts before merging"
    )
    mode.add_argument("--verify", type=Path, metavar="RUN", help="verify a fixed snapshot offline")


def main(args):
    if args.verify:
        check(not args.accounts, "--verify reads its own source list")
        out = args.verify
        report = verify(out, args.workspace / "data/seer-trace")
    else:
        aliases = args.accounts
        check(
            aliases
            and len(set(aliases)) == len(aliases)
            and all(re.fullmatch(accounts._ALIAS, name) for name in aliases),
            "specify distinct account aliases",
        )
        runs = _discover(args.workspace / "runs/seer-trace", aliases)
        if args.execute:
            inventory, _ = accounts.inventory(args.env_file)
            check(all(alias in inventory for alias in aliases), "unknown account alias")
            try:
                for alias in aliases:
                    resume = runs[alias][-1] if runs[alias] else None
                    path, _ = history.acquire(inventory[alias], args.workspace, resume=resume)
                    runs[alias].append(path)
            except online.RoomError as error:
                print(f"seertrace: {error}", file=sys.stderr)
                return 2
            except KeyboardInterrupt:
                return 130
        check(
            all(runs[name] for name in aliases),
            "missing completed history run for selected account",
        )
        out, report = build(args.workspace, runs)
    print(encode({"output": str(out), **report}))
    return int(bool(report["excluded_rows"]))
