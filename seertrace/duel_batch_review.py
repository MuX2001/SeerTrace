"""Verify a follow-up series against both local journals and each pair's archived replay."""

import argparse
import os
from pathlib import Path

from . import duel_batch, duel_replay, duel_review, duel_team, history, storage, trials
from .model import SIDES
from .storage import check, decode, digest, encode

OBJECTS = duel_batch.WORKSPACE / "data/seer-trace/objects"


def load(path):
    return decode(path.read_bytes())


def collect(root):
    plan = load(root / "schedule.json")
    check(plan["manifest"] == duel_batch.profile()["manifest"], "unexpected batch")
    prior = []
    for i, (group, n) in enumerate(plan["order"], 1):
        folder = root / f"{i:02}-{group}-{n}"
        if not (folder / "enemy.after.json").exists():
            break
        out = load(folder / "end.json")
        link = duel_review.linked_history(folder, out, out["settlements"], prior=prior)
        check(link, "missing paired history")
        prior.append(folder)
        creator = SIDES[(n - 1) % 2]
        config = (root / (group + ".json")).read_bytes()
        m = {
            "folder": root.name,
            "match": folder.name,
            "sources": {"plan": digest(config)},
            "game": i,
            "history": link,
            "ending": out,
            "window": [{"creator": creator}],
            "settlements": [out["settlements"]] * 2,
        }
        version = storage.decode(config)["client_version"]
        if version == duel_batch.VERSION:
            _, m["sources"]["reserve"] = duel_team.checked_reserve(
                folder, duel_batch.reserve_ids(group)
            )
        else:
            check(version == "seertrace.calibration/v1", "unknown calibration version")
        rooms = set()
        first_forced = min(
            (int(p.name.split("-")[1]) for p in folder.glob("replacement-*.json")),
            default=out["settlements"],
        )
        if group not in {"W0", "W1", "J0", "J1", "M0", "M1", *duel_batch.SUPPLEMENT}:
            first_forced = out["settlements"]
        for s in SIDES:
            card = list(trials.schedule(config, s))[n - 1]
            check(card == load(folder / f"{s}.card.json"), "altered card")
            view, m["sources"][s] = duel_review.journal(folder / f"{s}.jsonl", s)
            seat = view[0]
            check(
                seat["direction"] == "seat"
                and seat["room_creator"] == creator
                and seat["role"] == 1 + int(s != creator)
                and seat["verified_peer"]
                and (seat["mode"], seat["matching"], seat["rules"]) == (1, 2, 0),
                "bad seat",
            )
            rooms.add(seat["room_digest"])
            sent = [r for r in view if r["direction"] == "submitted" and r.get("turn")]
            check(len(sent) == out["settlements"], "wrong selection count")
            for step, entry in enumerate(sent, 1):
                check(
                    entry["turn"] == step and entry["cmd"] in (2405, 2406, 2407), "missing choice"
                )
                if step <= min(len(card["script"]), first_forced):
                    choice = card["script"][step - 1]["choice"]
                    if choice["action_type"] == "skill":
                        check(entry.get("skill_id") == choice["skill_id"], "unexpected skill")
                    elif choice["action_type"] == "item":
                        check(entry.get("item_id") == choice["item_id"], "unexpected item")
                    else:
                        check(entry.get("slot") == choice["slot"], "unexpected switch")
            accepted = [r for r in view if r["direction"] == "receive" and r.get("cmd") == 2405]
            check(
                len(accepted) == sum(r["cmd"] == 2405 for r in sent)
                and all(not r["body"] for r in accepted),
                "skill receipts disagree",
            )
        check(len(rooms) == 1, "different rooms")
        (row,) = duel_replay.paired_rows(folder, [m])
        yield row, m


def review(root, fetch=False, resume=None):
    data = list(collect(root))
    check(data and len({row["video"] for row, m in data}) == len(data), "duplicate or empty batch")
    out = root / "replay"
    if fetch:
        out.mkdir(mode=0o700, exist_ok=True)
        history.download([row for row, m in data], OBJECTS, out, resume=resume, private_pair=True)
    receipts = history._journal(out / "parts.jsonl")
    reports = []
    for row, m in data:
        ref = digest(row["video"])
        check(all((ref, k) in receipts for k in history._parts(row)), "missing replay part")
        blobs = {k: storage.retrieve(OBJECTS, receipts[ref, k]) for k in history._parts(row)}
        blobs["index"] = encode(history._target(row, private_pair=True)).encode()
        _, comparison = duel_replay.validate_match(row, m, root / m["match"], blobs)
        reports.append(m | {"comparison": comparison})
    result = {"schema": "seertrace.calibration-review/v1", "matches": reports}
    report = out / "verification.json"
    if fetch:
        with report.open("xb") as stream:
            stream.write((encode(result) + "\n").encode())
    else:
        check(load(report) == result, "different review output")
    return reports


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("roots", nargs="+", type=Path)
    cli.add_argument("--fetch", action="store_true")
    cli.add_argument("--resume", type=Path)
    args = cli.parse_args()
    os.umask(0o077)
    for root in args.roots:
        reports = review(root, args.fetch, args.resume)
        print(
            root.name,
            len(reports),
            {
                k: sum(m["comparison"][k] for m in reports)
                for k in ("parts", "rounds", "changes", "phases")
            },
            flush=True,
        )


if __name__ == "__main__":
    main()
