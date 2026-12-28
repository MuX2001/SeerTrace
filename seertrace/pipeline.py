"""All readers emit one trajectory per source match or one history index per response."""

from collections import Counter

from . import astra, exports, model, trials, unity
from .storage import check, decode, encode, manifest, retrieve

READERS = {
    "unity": unity.replay,
    "astra-field": astra.field,
    "astra-previews": astra.previews,
    "deepsee": exports.deepsee,
    "sequ": exports.history,
    "cn-history": exports.cn_history,
    "notes": trials.notes,
}


def ingest(adapter, blobs):
    if adapter == "astra-field":
        model.keys(blobs, ("opening", "continuation"))
    elif adapter == "astra-previews":
        model.keys(blobs, ("turns",))
    elif adapter == "unity":
        check("index" in blobs, "missing replay index")
    elif adapter == "notes":
        model.keys(blobs, ("input",), ("plan", "evidence"))
    else:
        model.keys(blobs, ("input",))
    records = list(READERS[adapter](blobs, manifest(blobs)))
    if adapter not in ("sequ", "cn-history"):
        for record in records:
            model.validate(record)
    return records


def _unity_counts(record):
    """Internal consistency diagnostics, independent of any battle simulator."""
    ctx = record["context"]
    counts = Counter(
        {
            "partial" if ctx["fragment"] else "with_marker": 1,
            "files": len(record["sources"]) - 1,
            "frames": ctx["frame_count"],
        }
    )
    roster = {}
    for turn in record["turns"]:
        priorities = []
        for event in turn["events"]:
            data = event["data"]
            if event["kind"] == "roster":
                roster[event["side"], data["slot"]] = data.get("pp", {})
            if event["kind"] != "attack_block":
                continue
            if data["max_hp"] == 0:
                counts["zero_cap"] += 1
            if data["hurt"] != data["real_hurt"]:
                counts["distinct_damage_fields"] += 1
            if data["skill_id"] == 0:
                counts["zero_skill"] += 1
                continue
            counts["nonzero_skill"] += 1
            if data["atk_times"] == 0:
                counts["skill_with_zero_times"] += 1
            if str(data["skill_id"]) in roster[event["side"], data["slot"]]:
                counts["skill_in_ready_slot"] += 1
            priorities.append(data["priority"])
        counts[f"rounds_with_{len(priorities)}_skill_ids"] += 1
        if len(priorities) == 2:
            first, second = priorities
            relation = "equal" if first == second else ("higher" if first > second else "lower")
            counts[f"first_priority_{relation}"] += 1
    return counts


def summarize(records):
    """Enforce split consistency and count views separately from source match keys."""
    splits, views = {}, set()
    origins, events, coverage, groups = Counter(), Counter(), Counter(), Counter()
    turns = entries = histories = 0
    native = Counter()
    check(records, "empty batch")
    for r in records:
        if r["schema"] == "seertrace.history/v1":
            histories += 1
            entries += len(r["entries"])
            continue
        key = r["match_id"]
        check(splits.setdefault(key, r["split"]) == r["split"], "match crosses splits")
        view = (key, r["origin"], r["context"].get("perspective"))
        check(view not in views, "duplicate match view")
        views.add(view)
        origins[r["origin"]] += 1
        if r["origin"] == "unity_replay":
            native.update(_unity_counts(r))
        for turn in r["turns"]:
            turns += 1
            for e in turn["events"]:
                events[e["basis"] + "/" + e["kind"]] += 1
                if e["kind"] == "coverage":
                    coverage[e["data"]["code"]] += 1
    groups.update(splits.values())
    return {
        "match_keys": len(splits),
        "unity": native,
        "match_splits": groups,
        "views": origins,
        "turn_rows": turns,
        "events": events,
        "coverage": coverage,
        "history_responses": histories,
        "history_rows": entries,
    }


def verify(records, root):
    """Rebuild entire batches from stored bytes, catching edits and dropped match rows."""
    groups = {}
    for record in records:
        key = (record["adapter"], encode(record["sources"]))
        groups.setdefault(key, []).append(record)
    for (adapter, _), batch in groups.items():
        blobs = {k: retrieve(root, v["sha256"]) for k, v in batch[0]["sources"].items()}
        rebuilt = ingest(adapter, blobs)
        check(encode(batch) == encode(rebuilt), "archive rebuild differs from batch")
    return summarize(records)


def describe(blobs):
    """List a private cache group even when the current reader cannot import it."""

    record = {
        "schema": "seertrace.cache/v1",
        **decode(blobs["index"]),
        "files": len(blobs) - 1,
        "has_bp": "bp" in blobs,
        "sources": manifest(blobs),
    }
    try:
        (trace,) = ingest("unity", blobs)
    except ValueError as exc:
        record.update(status="unparsed", error=str(exc))
    else:
        ctx = trace["context"]
        record.update(
            status="partial" if ctx["fragment"] else "with_marker",
            turns=len(trace["turns"]),
            frames=ctx["frame_count"],
            tail_bytes=ctx["attack_tail_bytes"],
        )
    return record


def from_index(records, root, selected=None):
    result = []
    for record in records:
        check(record["schema"] == "seertrace.cache/v1", "expected a cache index")
        if selected and record["key"] != selected:
            continue
        blobs = {k: retrieve(root, v["sha256"]) for k, v in record["sources"].items()}
        check(manifest(blobs) == record["sources"], "source manifest differs")
        check(
            decode(blobs["index"]) == {"key": record["key"], "day": record["day"]},
            "group key differs from archived index",
        )
        result.extend(ingest("unity", blobs))
    summarize(result)
    return result
