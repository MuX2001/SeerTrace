"""Local replay discovery. Keep account-bearing filenames out of normalized data."""

import re
from collections import defaultdict
from datetime import datetime

from .storage import check, digest, encode, lines

PART = re.compile(r"([0-9]+_[0-9]+_[0-9]+)_(bp|0|[1-9][0-9]*)\.replay")


def groups(root, selected=None):
    check(root.is_dir(), "expected the Unity record directory or a dated subdirectory")
    files = defaultdict(dict)
    for path in root.rglob("*.replay"):
        match = PART.fullmatch(path.name)
        check(match and path.is_file() and not path.is_symlink(), "unexpected .replay entry")
        day = datetime.strptime(path.parent.name, "%Y_%m_%d").date().isoformat()
        fingerprint = digest(match[1].encode())
        if selected and fingerprint != selected:
            continue
        group = files[(day, fingerprint)]
        check(match[2] not in group, "duplicate replay part")
        group[match[2]] = path
    check(files, "no matching cached replays")
    for (day, fingerprint), group in sorted(files.items()):
        # A pseudonymous descriptor lets the same reader run from the private store.
        index = {"day": day, "key": fingerprint}
        before = {k: p.stat() for k, p in group.items()}
        blobs = {k: p.read_bytes() for k, p in group.items()}
        for k, p in group.items():
            check(
                before[k].st_size == len(blobs[k])
                and before[k].st_mtime_ns == p.stat().st_mtime_ns,
                "replay changed during read",
            )
        yield blobs | {"index": encode(index).encode()}


def _inventory(rows):
    inventory = {}
    for row in rows:
        check(row["schema"] == "seertrace.cache/v1", "expected a cache index")
        key = row["day"], row["key"]
        check(key not in inventory, "duplicate group in cache index")
        check(re.fullmatch("[a-f0-9]{64}", key[1]), "invalid cache group key")
        sources = row["sources"]
        parts = {k: v for k, v in sources.items() if k != "index"}
        check("index" in sources and len(parts) == row["files"], "invalid cache file count")
        inventory[key] = (row["status"], parts)
    check(inventory, "empty cache index")
    return inventory


def changes(previous, current):
    """Compare two snapshots by group and part. Ignore filesystem timestamps."""
    if previous.is_dir():
        previous = previous / "cache-index.jsonl"
    raw = previous.read_bytes()
    before = _inventory(row for _, row in lines(raw))
    after = _inventory(current)
    added = removed = modified = same = 0
    updates = []
    for day, key in sorted(before.keys() | after.keys()):
        old_status, old = before.get((day, key), (None, {}))
        new_status, new = after.get((day, key), (None, {}))
        new_parts = len(new.keys() - old.keys())
        lost_parts = len(old.keys() - new.keys())
        common = old.keys() & new.keys()
        altered = sum(old[part] != new[part] for part in common)
        added += new_parts
        removed += lost_parts
        modified += altered
        same += len(common) - altered
        if new_parts or lost_parts or altered or old_status != new_status:
            updates.append(
                {
                    "day": day,
                    "key": key,
                    "before": old_status,
                    "after": new_status,
                    "added": new_parts,
                    "removed": lost_parts,
                    "modified": altered,
                }
            )
    return {
        "previous_index_sha256": digest(raw),
        "groups_added": len(after.keys() - before.keys()),
        "groups_removed": len(before.keys() - after.keys()),
        "files_added": added,
        "files_removed": removed,
        "files_modified": modified,
        "files_unchanged": same,
        "net_files": added - removed,
        "groups": updates,
    }
