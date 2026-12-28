"""Compare mode 6 private replays with two authorized live journals. No login."""

import argparse
import os
from pathlib import Path

from . import duel_review, exports, history, pipeline, storage, unity
from .model import SIDES
from .storage import check, decode, digest, encode


def paired_rows(pair, matches):
    listings = {}
    for side in SIDES:
        rows = exports.read_history((pair / f"{side}.pair").read_bytes())
        listings[side] = {digest(r["video"]): r for r in rows}
        check(len(rows) == len(listings[side]), "duplicate history reference")
    result = []
    for m in matches:
        linked = m["history"]
        check(linked and m["ending"], "need both endings and confirmed history")
        a, b = (listings[s][linked["key"]] for s in SIDES)
        check(
            a["me"] == b["foe"]
            and a["foe"] == b["me"]
            and a["winner"] == b["winner"]
            and a["video"] == b["video"]
            and a["mePickInfos"] == b["foePickInfos"]
            and a["foePickInfos"] == b["mePickInfos"]
            and all(
                history._target(r, private_pair=True)
                and r["totalTurn"] == linked["turns"]
                and r["finishTm"] == linked["finish"]
                and not r["meBanInfos"]
                for r in (a, b)
            ),
            "unverified private history reference",
        )
        result.append(a)
    check(
        result and len({r["video"] for r in result}) == len(result), "duplicate or empty replay set"
    )
    return result


def _roster(body):
    src = unity.Reader(body)
    _, _, sides, team = unity._roster(src, sizes=(2,))
    src.done()
    return sides, team


def validate_match(row, m, folder, blobs):
    (record,) = pipeline.ingest("unity", blobs)
    check(
        not record["context"]["fragment"]
        and len(record["turns"]) == row["totalTurn"] == m["settlements"][0],
        "wrong replay duration",
    )
    raw = {code: [] for code in (2503, 2504, 2505, 2595, 2407, 2406)}
    for index in range(row["totalTurn"] + 2):
        for _, cmd, reader in unity.frames(blobs[str(index)]):
            if cmd in raw:
                raw[cmd].append(reader.data)
    sides, team = _roster(raw[2503][0])
    accounts = {"player": row["me"], "enemy": row["foe"]}
    check(set(sides) == set(accounts.values()), "wrong replay actors")
    end = record["turns"][-1]["events"][-1]
    check(
        end["kind"] == "end"
        and end["data"]["marker_side"] == sides.get(row["winner"])
        and accounts.get(m["ending"]["winner"]) == row["winner"],
        "ending mismatch",
    )
    replacements = 0
    for side, uid in accounts.items():
        view, sha = duel_review.journal(folder / f"{side}.jsonl", side)
        check(m["sources"][side] == sha, "changed live view")

        def received(cmd, view=view):
            return [r["body"] for r in view if r.get("cmd") == cmd and r["direction"] == "receive"]

        _, own = _roster(received(2503)[0])
        lineup = [p for (actor, key), p in team.items() if actor == uid]
        check(all(own[k] == p for k, p in team.items() if k[0] == uid), "own team mismatch")
        picks = row[("me" if side == "player" else "foe") + "PickInfos"]
        check([p["pet_id"] for p in lineup] == picks[::2], "history picks differ")
        for code in (2504, 2505, 2595):
            check(received(code) == raw[code], f"live and replay differ at {code}")
        check(list(filter(None, received(2406))) == raw[2406], "item events differ")
        # Only the operator's own replacement has private PP in the live view.
        for a, b in zip(filter(None, received(2407)), raw[2407], strict=True):
            check(a[:12] == b[:12], "replacement actor mismatch")
            if int.from_bytes(a[:4], "big") == uid:
                check(a == b, "owner replacement differs")
                replacements += 1
    check(replacements == len(raw[2407]), "unconfirmed replacement")
    return record, {
        "game": m["game"],
        "rounds": len(raw[2505]),
        "phases": len(raw[2595]),
        "changes": replacements,
        "parts": len(blobs) - 1,
        "creator_first_in_roster": sides[accounts[m["window"][0]["creator"]]] == "player",
        "match_id": record["match_id"],
    }


def verify(review, pair, objects, *, fetch=False, save=False):
    summary = decode((review / "summary.json").read_bytes())
    check(
        summary["schema"] == "seertrace.duel-review/v1" and summary["origin"] == "private_live",
        "expected private duel review",
    )
    matches = summary["matches"]
    rows = paired_rows(pair, matches)
    output = review / "replay"
    if fetch:
        output.mkdir(mode=0o700, exist_ok=False)
        history.download(rows, objects, output, private_pair=True)
    receipts = history._journal(output / "parts.jsonl")
    results = []
    traces = []
    for row, m in zip(rows, matches, strict=True):
        ref = digest(row["video"])
        check(all((ref, k) in receipts for k in history._parts(row)), "incomplete replay")
        blobs = {k: storage.retrieve(objects, receipts[ref, k]) for k in history._parts(row)}
        blobs["index"] = encode(history._target(row, private_pair=True)).encode()
        check(
            Path(m["folder"]).name == m["folder"] and Path(m["match"]).name == m["match"],
            "expected local trial names",
        )
        folder = review.parent / m["folder"] / m["match"]
        trace, report = validate_match(row, m, folder, blobs)
        results.append(report)
        traces.append(trace)
        if save:
            storage.archive(objects, {"index": blobs["index"]})
    totals = {
        k: sum(r[k] for r in results)
        for k in ("rounds", "phases", "changes", "parts", "creator_first_in_roster")
    }
    totals["matches"] = len(results)
    data = {"schema": "seertrace.duel-replay/v1", "totals": totals, "comparisons": results}
    for name, content in (("verification.json", [data]), ("trajectories.jsonl", traces)):
        payload = "".join(encode(r) + "\n" for r in content).encode()
        if save:
            with (output / name).open("xb") as f:
                f.write(payload)
        else:
            check((output / name).read_bytes() == payload, "changed output")
    return totals


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("review", type=Path)
    cli.add_argument("pair", type=Path, help="duel run with both final .pair listings")
    cli.add_argument(
        "--fetch",
        action="store_true",
        help="retrieve paired replays and save, otherwise verify offline",
    )
    args = cli.parse_args()
    os.umask(0o077)
    objects = Path.home() / "workspace/data/seer-trace/objects"
    print(encode(verify(args.review, args.pair, objects, fetch=args.fetch, save=args.fetch)))


if __name__ == "__main__":
    main()
