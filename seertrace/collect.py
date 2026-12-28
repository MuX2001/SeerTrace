"""One local collection pass. Persistent originals in data, derived views in runs."""

import csv
import os
from datetime import datetime
from pathlib import Path
from subprocess import check_output

from . import cache, calibration, pipeline, storage


def default_record_dir():
    if os.environ.get("SEERTRACE_RECORD"):
        return Path(os.environ["SEERTRACE_RECORD"])
    # Ask Windows for the current profile instead of enumerating other users.
    profile = check_output(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; $env:USERPROFILE",
        ],
        encoding="utf-8",
    ).strip()
    home = check_output(["wslpath", "-u", profile], encoding="utf-8").strip()
    return Path(home) / "AppData/LocalLow/taomee/赛尔号/record"


def _jsonl(path, rows):
    with path.open("x", encoding="utf-8") as stream:
        for row in rows:
            stream.write(storage.encode(row) + "\n")


def _review(traces, stream):
    writer = csv.writer(stream)
    fields = (
        "side",
        "slot",
        "pet_id",
        "skill_id",
        "atk_times",
        "hurt",
        "real_hurt",
        "crit",
        "priority",
        "hp",
        "max_hp",
    )
    writer.writerow(
        [
            "match",
            "source_day",
            "partial",
            "round",
            "block",
            *fields,
            "changes_in_fragment",
            "items_in_fragment",
            "final_changes",
            "stages",
            "statuses",
        ]
    )
    for trace in traces:
        ctx = trace["context"]
        for turn in trace["turns"]:
            events = turn["events"]
            changes, items, final = [], [], []
            snapshots = {}
            for e in events:
                if e["kind"] == "change":
                    target = changes if e["ref"]["asset"] == str(turn["turn"]) else final
                    target.append(f"{e['side']}/{e['data']['slot']}/{e['data']['pet_id']}")
                if e["kind"] == "item_record":
                    items.append(f"{e['side']}/{e['data']['item_id']}")
                if e["kind"] == "snapshot" and e["data"]["phase"] == "settlement":
                    snapshots[e["side"]] = e["data"]
            for j, block in enumerate((e for e in events if e["kind"] == "attack_block"), 1):
                side = block["side"]
                data = block["data"] | {"side": side}
                row = [trace["match_id"], ctx["source_date"], ctx["fragment"], turn["turn"], j]
                row.extend(data[k] for k in fields)
                row.extend("|".join(v) for v in (changes, items, final))
                row.extend(storage.encode(snapshots[side].get(k)) for k in ("stages", "statuses"))
                writer.writerow(row)


def collect(root, workspace, since=None):
    data = workspace / "data/seer-trace"
    objects = data / "objects"
    now = datetime.now().astimezone()
    out = workspace / "runs/seer-trace" / now.strftime("%Y-%m-%d_%H%M%S_%f_unity")
    out.mkdir(mode=0o700, parents=True)
    index = []
    for blobs in cache.groups(root):
        storage.archive(objects, blobs)
        index.append(pipeline.describe(blobs))
    return write_collection(index, data, out, now, since=since)


def write_collection(index, data, out, now, *, since=None, details=None, library=None):
    """Rebuild and verify a set of archived replay groups, then write derived views."""
    objects = data / "objects"
    _jsonl(out / "cache-index.jsonl", index)
    # Retain the index independently of any run or client eviction.
    content = (out / "cache-index.jsonl").read_bytes()
    storage.archive(data / "manifests", {"cache": content})
    supported = [row for row in index if row["status"] != "unparsed"]
    skipped = [row["key"] for row in index if row["status"] == "unparsed"]
    records = pipeline.from_index(supported, objects) if supported else []
    _jsonl(out / "trajectories.jsonl", records)
    saved = [row for _, row in storage.lines((out / "trajectories.jsonl").read_bytes())]
    summary = pipeline.verify(saved, objects) if saved else {}
    for subdir in ("matches", "calibration"):
        (out / subdir).mkdir()
    for trace in records:
        name = trace["match_id"].split("/")[1] + ".json"
        _jsonl(out / "matches" / name, [trace])
        _jsonl(out / "calibration" / name, [calibration.project(trace)])
    with (out / "review.csv").open("x", encoding="utf-8", newline="") as stream:
        _review(records, stream)
    summary.update(
        collected_at=now.isoformat(),
        index_sha256=storage.digest(content),
        groups_found=len(index),
        unparsed=skipped,
    )
    if since is not None:
        summary["changes"] = cache.changes(since, index)
    if details is not None:
        summary["history"] = details
    if library is not None:
        summary["library"] = library
    _jsonl(out / "summary.json", [summary])
    return {"output": str(out), **summary}
