"""Read one account's current CN history and its Unity replay parts without a GUI."""

import asyncio
import csv
import re
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, build_opener

from . import accounts, collect, exports, online, pipeline, storage, unity
from .storage import check, digest, encode

_CN = timezone(timedelta(hours=8))
_REFERENCE = re.compile(rb"(\d{4}_\d{2}_\d{2})/([1-9]\d{0,9}_[1-9]\d{0,9}_[1-9]\d{9})")
_BASE = "http://seer-cosuploader.61.com/seer/product/"
_MAX_PART = 4 * 1024 * 1024


def _target(row, *, private_pair=False):
    """Accept only a listed, supported two-party match and its exact dated stem."""
    match = _REFERENCE.fullmatch(row["video"])
    allowed = (6,) if private_pair else (1, 2, 9)
    if not match or row["mode"] not in allowed or not 1 <= row["totalTurn"] <= 500:
        return None
    day, stem = match.groups()
    a, b, start = map(int, stem.split(b"_"))
    if a == b or {a, b} != {row["me"], row["foe"]} or start > row["finishTm"]:
        return None
    if datetime.fromtimestamp(start, _CN).strftime("%Y_%m_%d").encode() != day:
        return None
    return {"day": day.decode().replace("_", "-"), "key": digest(stem)}


def _parts(row):
    opening = ["0"] if row["mode"] == 6 else ["0", "bp"]
    return [*opening, *(str(i) for i in range(1, row["totalTurn"] + 2))]


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _get(opener, row, part, *, private_pair=False):
    # This is the client's plain HTTP asset service. No cookies, login data,
    # redirects, custom hosts or user-supplied URLs. Validate the response offline.
    check(
        _target(row, private_pair=private_pair) and part in _parts(row),
        "unexpected replay reference",
    )
    url = _BASE + row["video"].decode("ascii") + "_" + part + ".replay"
    for attempt in range(2):
        time.sleep(0.1 if attempt == 0 else 1)
        try:
            with opener.open(url, timeout=12) as response:
                if response.status != 200:
                    return None, "unexpected_response"
                raw = response.read(_MAX_PART + 1)
                if not 0 < len(raw) <= _MAX_PART:
                    return None, "invalid_length"
                if response.headers.get("Content-Length") not in (None, str(len(raw))):
                    continue
                return raw, None
        except HTTPError as exc:
            exc.close()
            if exc.code < 500 or attempt:
                return None, f"http_{exc.code}"
        except (HTTPException, OSError):
            pass
    return None, "transfer_error"


def _journal(path, *, resume=False):
    raw = path.read_bytes()
    if resume and not raw.endswith(b"\n"):
        # An interruption may leave one incomplete final receipt. Fetch it again.
        raw = raw.rpartition(b"\n")[0]
    return receipts(raw)


def receipts(raw):
    saved = {}
    for _, event in storage.lines(raw):
        if "sha256" in event:
            key = event["reference"], event["part"]
            check(key not in saved, "duplicate replay part")
            saved[key] = event["sha256"]
    return saved


def download(rows, objects, out, resume=None, *, private_pair=False):
    """Append a receipt after each archived part. Resume only current listed rows."""
    previous = _journal(resume / "parts.jsonl", resume=True) if resume else {}
    opener = build_opener(_NoRedirect)
    counts = Counter(row["video"] for row in rows)
    with (out / "parts.jsonl").open("x", encoding="utf-8") as log:
        for i, row in enumerate(rows, 1):
            if counts[row["video"]] != 1 or not _target(row, private_pair=private_pair):
                continue
            ref = digest(row["video"])
            for part in _parts(row):
                receipt = {"reference": ref, "part": part}
                if prior := previous.get((ref, part)):
                    storage.retrieve(objects, prior)
                    receipt.update(sha256=prior, reused=True)
                else:
                    raw, error = (
                        _get(opener, row, part, private_pair=True)
                        if private_pair
                        else _get(opener, row, part)
                    )
                    if error:
                        receipt.update(error=error)
                    else:
                        storage.archive(objects, {part: raw})
                        receipt.update(sha256=digest(raw), reused=False)
                print(encode(receipt), file=log, flush=True)
                if receipt.get("error") in {"http_401", "http_403", "http_429", "transfer_error"}:
                    return
                if "error" in receipt and part == "0":
                    break
            print(f"history {i}/{len(rows)}", file=sys.stderr, flush=True)


def _link(row, blobs, trace):
    """Bind by BOTH actors and their ordered draft slots, independent of roster order."""
    opening = next(unity.frames(blobs["0"]))[2]
    _, _, sides, _ = unity._roster(opening)
    opening.done()
    check(set(sides) == {row["me"], row["foe"]}, "history participants differ")
    check(int.from_bytes(blobs["bp"][:4], "little") == row["mode"], "history mode differs")
    check(
        not trace["context"]["fragment"] and len(trace["turns"]) == row["totalTurn"],
        "history turn count differs",
    )
    draft = {e["side"]: e["data"] for e in trace["turns"][0]["events"] if e["kind"] == "draft"}
    for party in ("me", "foe"):
        data = draft[sides[row[party]]]
        for field, expected in (
            ("Ban", data.get("first_two", data.get("first_three"))),
            ("Pick", data["selected"]),
        ):
            values = row[party + field + "Infos"]
            check(
                len(values) == len(expected) * 2 and values[::2] == expected,
                "history draft differs",
            )
    end = trace["turns"][-1]["events"][-1]
    check(end["kind"] == "end", "missing replay end")
    marker = end["data"]["marker_side"]
    winner = sides.get(row["winner"])
    return {
        "local_side": sides[row["me"]],
        "marker_side": marker,
        "winner_marker_agree": marker == winner if winner and marker else None,
    }


def reconcile(rows, saved, objects, *, archive=False):
    """Account for every row. Only complete, individually bound replays enter the batch."""
    results, index = [], []
    counts = Counter(row["video"] for row in rows)
    for number, row in enumerate(rows, 1):
        ref = digest(row["video"]) if row["video"].strip() else None
        result = {"row": number, "reference": ref, "status": "listed"}
        results.append(result)
        if saved is None:
            continue
        target = _target(row)
        if ref is None or not target:
            result["status"] = "unsupported"
            continue
        if counts[row["video"]] != 1:
            result["status"] = "duplicate"
            continue
        parts = _parts(row)
        blobs = {p: storage.retrieve(objects, saved[ref, p]) for p in parts if (ref, p) in saved}
        result.update(key=target["key"], files=len(blobs))
        if len(blobs) != len(parts):
            result.update(
                status="partial" if blobs else "unavailable",
                missing=[part for part in parts if part not in blobs],
            )
            continue
        blobs["index"] = encode(target).encode()
        described = pipeline.describe(blobs)
        if described["status"] == "unparsed":
            result.update(status="unparsed", error=described["error"])
            continue
        (trace,) = pipeline.ingest("unity", blobs)
        try:
            linked = _link(row, blobs, trace)
        except ValueError as error:
            result.update(status="mismatch", error=str(error))
            continue
        if archive:
            storage.archive(objects, {"index": blobs["index"]})
        index.append(described)
        result.update(status="verified", **linked)
    return results, index


def _table(out, entries, results, *, by_account=False):
    name = "accounts.csv" if by_account else "history.csv"
    with (out / name).open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                *(["账号", "采集次数"] if by_account else []),
                "列表序号",
                "结束时间（北京时间）",
                "模式码",
                "回合数",
                "结果",
                "己方赛前分",
                "己方赛后分",
                "对手赛前分",
                "对手赛后分",
                "己方禁用栏",
                "己方上场",
                "对手禁用栏",
                "对手上场",
                "回放状态",
                "己方在回放中的位置",
                "回放索引",
            ]
        )
        pairs = list(zip(entries, results, strict=True))
        if not by_account:
            pairs.reverse()
        for entry, match in pairs:
            finish = datetime.fromtimestamp(entry["finish_tm_raw"], _CN)
            writer.writerow(
                [
                    *([match["account"], match["observations"]] if by_account else []),
                    match["row"],
                    finish.strftime("%Y-%m-%d %H:%M:%S"),
                    entry["mode_code"],
                    entry["total_turn"],
                    {"win": "胜", "loss": "负", None: "未判定"}[entry["result"]],
                    *(
                        entry[side][field]
                        for side in ("self", "opponent")
                        for field in ("score_before", "score_after")
                    ),
                    *(
                        " ".join(map(str, entry[k][::2]))
                        for k in ("meBanInfos", "mePickInfos", "foeBanInfos", "foePickInfos")
                    ),
                    match["status"],
                    match.get("local_side"),
                    match.get("key"),
                ]
            )


def _report(entries, results):
    return {
        "rows": len(entries),
        "listed_turns": sum(entry["total_turn"] for entry in entries),
        "modes": Counter(str(entry["mode_code"]) for entry in entries),
        "results": Counter(entry["result"] or "unknown" for entry in entries),
        "replays": Counter(result["status"] for result in results),
        "files": sum(result.get("files", 0) for result in results),
        "marker_conflicts": sum(result.get("winner_marker_agree") is False for result in results),
    }


def _read_lines(path):
    return [item for _, item in storage.lines(path.read_bytes())]


def _review(out, data, *, verify=False):
    """Reconstruct the binding from the raw listing and the individually hashed assets."""
    objects = data / "objects"
    query = storage.decode((out / "query.json").read_bytes())
    raw = storage.retrieve(objects, query["history_sha256"])
    (listing,) = pipeline.ingest("cn-history", {"input": raw})
    check(_read_lines(out / "history.jsonl") == [listing], "history index changed")
    receipts = None if query.get("list_only", False) else _journal(out / "parts.jsonl")
    results, index = reconcile(exports.read_history(raw), receipts, objects, archive=not verify)
    report = _report(listing["entries"], results)
    manifests = data / "manifests"
    files = ["query.json", "history.jsonl", "results.jsonl", "cache-index.jsonl"]
    if receipts is not None:
        files.append("parts.jsonl")
    if verify:
        for name in files:
            storage.retrieve(manifests, digest((out / name).read_bytes()))
        check(results == _read_lines(out / "results.jsonl"), "history linkage changed")
        check(index == _read_lines(out / "cache-index.jsonl"), "replay index changed")
        traces = pipeline.from_index(index, objects) if index else []
        check(traces == _read_lines(out / "trajectories.jsonl"), "replay batch changed")
        check(
            storage.decode((out / "summary.json").read_bytes())["history"] == report,
            "history summary changed",
        )
    else:
        collect._jsonl(out / "results.jsonl", results)
        _table(out, listing["entries"], results)
        collect.write_collection(index, data, out, datetime.now().astimezone(), details=report)
        storage.archive(manifests, {f: (out / f).read_bytes() for f in files})
    return report


async def _listing(account):
    server = await online.game_server()
    async with online.connect(account, None, server) as session:
        return await session.history()


def acquire(account, workspace, *, list_only=False, resume=None):
    if resume is not None:
        prior = storage.decode((resume / "query.json").read_bytes())
        check(
            prior["account"] == account.alias and (resume / "parts.jsonl").is_file(),
            "resume needs a replay run for this account",
        )
    data = workspace / "data/seer-trace"
    now = datetime.now().astimezone()
    out = (
        workspace
        / "runs/seer-trace"
        / (now.strftime("%Y-%m-%d_%H%M%S_%f_") + account.alias + "-history")
    )
    raw = asyncio.run(_listing(account))
    out.mkdir(parents=True, mode=0o700)
    print(out, file=sys.stderr, flush=True)
    storage.archive(data / "objects", {"input": raw})
    query = {
        "account": account.alias,
        "requested_at": now.isoformat(),
        "command": 41313,
        "filter": "all",
        "history_sha256": digest(raw),
        "list_only": list_only,
    }
    collect._jsonl(out / "query.json", [query])
    rows = exports.read_history(raw)
    check(all(row["me"] == account.uid for row in rows), "history account mismatch")
    collect._jsonl(out / "history.jsonl", pipeline.ingest("cn-history", {"input": raw}))
    if not list_only:
        download(rows, data / "objects", out, resume)
    return out, _review(out, data)


def add_parser(commands):
    parser = commands.add_parser("history", help=__doc__, description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--account", type=str.upper, help="single alias from the local file")
    selection.add_argument("--verify", type=Path, metavar="RUN", help="rebuild offline")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--workspace", type=Path, default=Path.home() / "workspace")
    parser.add_argument("--execute", action="store_true", help="connect, otherwise preview only")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list-only", action="store_true", help="skip all replay transfers")
    mode.add_argument(
        "--resume", type=Path, metavar="RUN", help="reuse archived parts after re-listing"
    )


def main(args):
    try:
        if args.verify:
            check(not (args.execute or args.resume or args.list_only), "--verify is offline")
            out = args.verify
            report = _review(out, args.workspace / "data/seer-trace", verify=True)
        else:
            inventory, _ = accounts.inventory(args.env_file)
            check(args.account in inventory, "unknown account alias")
            if not args.execute:
                print(
                    encode(
                        {"execute": False, "account": args.account, "replays": not args.list_only}
                    )
                )
                return 0
            out, report = acquire(
                inventory[args.account],
                args.workspace,
                list_only=args.list_only,
                resume=args.resume,
            )
        print(encode({"output": str(out), **report}))
        return int(bool(set(report["replays"]) - {"listed", "verified"}))
    except (KeyboardInterrupt, asyncio.CancelledError):
        return 130
    except online.RoomError as exc:
        print(f"seertrace: {exc}", file=sys.stderr)
        return 2
