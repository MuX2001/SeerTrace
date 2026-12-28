"""Supervised local playback of the signed-in user's visible history on Windows."""

import argparse
import hashlib
import itertools
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import cache, collect, pipeline, storage
from .desktop import Desktop, Stopped


@dataclass(frozen=True)
class Row:
    y: int
    ink: bytes

    @property
    def key(self):
        return hashlib.sha256(self.ink).hexdigest()

    def distance(self, other):
        return max(abs(a - b) for a, b in zip(self.ink, other.ink, strict=True))


def red(frame, x, y):
    return frame[(y * 1600 + x) * 3 + 2]


def history(frame):
    # Client coordinates, 1600 x 900. Back, menu tiles, dark gap, filter arrow.
    return (
        all(
            red(frame, x, y) > 205
            for x, y in ((103, 32), (116, 20), (290, 24), (316, 40), (295, 41))
        )
        and red(frame, 310, 25) < 70
        and 128 <= red(frame, 1545, 111) < 165
        and red(frame, 1536, 116) < 50
        and red(frame, 1505, 96) < 50
    )


def rows(frame):
    """Locate the four bright bars of Details AND the blade and reel of Replay."""
    if not history(frame):
        return []
    result = []
    for y in range(181, 785):
        if red(frame, 1386, y) < 210 or red(frame, 1386, y - 1) >= 210:
            continue
        bright = [(1386, j) for j in (1, 10, 18, 26)] + [
            (1481, 3),
            (1481, 7),
            (1481, 20),
            (1492, 12),
            (1501, 5),
            (1510, 18),
            (1510, 28),
        ]
        dark = [(1386, j) for j in (6, 14, 22, 32)] + [(1481, 14), (1492, 3), (1492, 24), (1510, 8)]
        if any(red(frame, x, y + j) < 205 for x, j in bright):
            continue
        if any(red(frame, x, y + j) > 125 for x, j in dark):
            continue
        result.append(Row(y + 14, stamp(frame, y + 14)))
    return result


def stamp(frame, y):
    # Timestamp area, excluding account names and profile images.
    return bytes(
        min(255, round(sum(max(0, red(frame, x, y + j) - 52) for j in band) / 8))
        for band in (range(-23, 2), range(13, 38))
        for x in range(1160, 1320)
    )


def same(a, b):
    # Position can shift by a fraction of a pixel during scrolling. The date
    # and time are a navigation aid, never a game ID.
    return a.distance(b) <= 10


def stationary(a, b):
    return len(a) == len(b) and all(x.y == y.y and same(x, y) for x, y in zip(a, b))


def validate_view(view):
    if not view or any(abs(b.y - a.y - 158) > 1 for a, b in itertools.pairwise(view)):
        raise Stopped("unrecognized history list or missing row")
    if view[0].y > 354 or view[-1].y < 639:
        raise Stopped("unrecognized edge of list")
    for i, item in enumerate(view):
        if not 5500 <= sum(item.ink) <= 10000 or any(same(item, v) for v in view[:i]):
            raise Stopped("missing or ambiguous timestamp")


def overlap(old, new):
    count = [
        n
        for n in range(1, min(len(new), len(old)) + 1)
        if all(same(a, b) for a, b in zip(old[-n:], new[:n]))
    ]
    if len(count) != 1:
        raise Stopped("scroll lost its overlap with the previous rows")
    return count[0]


def stable_view(ui, timeout=6):
    stop = time.monotonic() + timeout
    last = []
    stable = 0
    while time.monotonic() < stop:
        view = rows(ui.capture())
        stable = stable + 1 if view and stationary(last, view) else 0
        if stable >= 2:
            validate_view(view)
            return view
        last = view
        time.sleep(0.23)
    raise Stopped("no stable replay list")


def ensure_view(ui, view):
    if not stationary(view, rows(ui.capture())):
        raise Stopped("history view changed before input")


def move(ui, view, direction):
    ensure_view(ui, view)
    ui.input(direction)
    time.sleep(0.65)
    new = stable_view(ui)
    if stationary(view, new):
        return new, 0
    n = overlap(view, new) if direction == "down" else overlap(new, view)
    delta = (view[-n].y - new[0].y) if direction == "down" else new[-n].y - view[0].y
    if not 0 < delta < 380:
        raise Stopped("unexpected scroll distance")
    return new, delta


def top(ui):
    view = stable_view(ui)
    for _ in range(70):
        new, delta = move(ui, view, "up")
        if not delta:
            if not 200 <= new[0].y <= 235:
                raise Stopped("top of list unconfirmed")
            return new
        view = new
    raise Stopped("scroll limit reaching top")


def resume_anchor(view, records):
    """Resume only at an exact pair of timestamps from an interrupted pass."""
    starts = [r for r in records if r.get("requested")]
    if len(starts) < 2 or records[-1].get("reached_end") is not False:
        raise Stopped("need an interrupted playback pass with at least two requested rows")
    a, b = starts[-2:]
    matches = [
        i
        for i, (left, right) in enumerate(itertools.pairwise(view))
        if (left.key, right.key) == (a["stamp_sha256"], b["stamp_sha256"])
    ]
    if len(matches) != 1 or a["row"] + 1 != b["row"]:
        raise Stopped("cannot locate the last two rows, use --first to count from the top")
    base = b["row"] - matches[0] - 2
    if base < 0:
        raise Stopped("list position differs from the previous run")
    completed = any(r.get("row") == b["row"] and "status" in r for r in records)
    return base, b["row"] + int(completed)


def walk(ui, on_row, resume=None):
    if resume is None:
        view = top(ui)
        base, start = 0, 1
    else:
        view = stable_view(ui)
        base, start = resume_anchor(view, resume)
    agenda = []
    n = 0
    for _ in range(100):
        for r in view[n:]:
            if any(same(old, r) for old in agenda):
                raise Stopped("ambiguous row or repeated viewport")
            agenda.append(r)
            number = base + len(agenda)
            if number >= start:
                on_row(number, view, r)
        new, delta = move(ui, view, "down")
        if not delta:
            if not 720 <= new[-1].y <= 797:
                raise Stopped("bottom of list unconfirmed")
            return base + len(agenda)
        n = overlap(view, new)
        view = new
    raise Stopped("scroll limit reaching bottom")


def draft_button(frame):
    # Only sampled while waiting for the playback we just requested. Check
    # both letter shapes, their background, and the back arrow.
    on = (
        (810, 796),
        (810, 804),
        (810, 812),
        (818, 804),
        (826, 796),
        (826, 800),
        (826, 812),
        (834, 806),
        (103, 32),
        (116, 20),
    )
    off = ((814, 800), (816, 808), (832, 800), (836, 810), (738, 799), (858, 804))
    return (
        not history(frame)
        and all(red(frame, *p) > 165 for p in on)
        and all(42 <= red(frame, *p) <= 85 for p in off)
    )


def replay_controls(frame):
    # A live battle lacks this combination of round navigation, double arrow,
    # detailed report, and the playback exit icon. No generic back action.
    bright = (
        (714, 754),
        (714, 774),
        (735, 762),
        (866, 762),
        (888, 754),
        (888, 774),
        (740, 824),
        (740, 836),
        (750, 830),
        (760, 830),
        (770, 830),
        (830, 821),
        (830, 836),
        (839, 818),
        (839, 842),
        (909, 818),
        (922, 818),
        (909, 830),
        (922, 830),
        (931, 830),
        (909, 842),
        (922, 842),
    )
    dark = (
        (720, 754),
        (729, 774),
        (880, 754),
        (880, 774),
        (760, 818),
        (770, 842),
        (839, 821),
        (839, 830),
        (914, 830),
        (922, 821),
        (922, 836),
    )
    return (
        not history(frame)
        and all(170 <= red(frame, *p) <= 230 for p in bright)
        and all(red(frame, *p) < 100 for p in dark)
    )


def names(root):
    # Cheap poll on WSL. Actual byte verification follows each addition and
    # the final collection also catches same-name rewrites.
    found = set()
    for day in root.iterdir():
        if day.is_symlink() or not day.is_dir():
            continue
        for filename in os.listdir(day):
            part = cache.PART.fullmatch(filename)
            if part:
                found.add((day.name, storage.digest(part[1].encode()), part[2]))
    return found


def additions(before, current):
    if before - current:
        raise Stopped("files disappeared during playback")
    extra = current - before
    keys = {k for day, k, part in extra}
    if len(keys) > 1:
        raise Stopped("multiple replay groups changed, attribution ambiguous")
    return next(iter(keys), None), len(extra)


def open_replay(ui, view, row, root):
    before = last = names(root)
    ensure_view(ui, view)
    ui.input("replay", row.y)
    start = updated = time.monotonic()
    away = skipped = draft = leaving = False
    back = viewer = None
    verified = None
    while time.monotonic() - start < 90:
        time.sleep(0.45)
        frame = ui.capture()
        now = time.monotonic()
        if replay_controls(frame):
            viewer = viewer or now
        else:
            viewer = None
        if not history(frame):
            away = True
            back = None
            if not (skipped or leaving) and now - start < 12 and draft_button(frame):
                if draft:
                    ui.input("draft")
                    skipped = True
                draft = True
            else:
                draft = False
        elif away and stationary(view, rows(frame)):
            back = back or now
        else:
            back = None
        if not away and now - start > 12:
            raise Stopped("no transition after replay click")
        current = names(root)
        key, count = additions(before, current)
        if current != last:
            last = current
            updated = now
            verified = None
        if now - updated < 2 or (back is None and viewer is None):
            continue
        if key:
            if verified is None:
                (blobs,) = cache.groups(root, key)
                row_info = pipeline.describe(blobs)
                if names(root) != current:
                    continue
                if row_info["status"] != "with_marker" and now - updated < 10:
                    continue
                verified = {
                    "status": row_info["status"],
                    "group": key,
                    "turns": row_info.get("turns"),
                }
        elif not verified:
            if now - (back or viewer) < 6:
                continue
            verified = {"status": "no_new_files"}
        if back is not None and now - back >= 1.5:
            return {"added": count, "skipped_draft": skipped, "exited_viewer": leaving, **verified}
        if (
            not leaving
            and viewer is not None
            and now - viewer > 1
            and replay_controls(ui.capture())
        ):
            ui.input("leave")
            leaving = True
    raise Stopped("timed out waiting for return to the same list and a stable cache")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--scan", action="store_true", help="scroll and count rows without opening replays"
    )
    mode.add_argument(
        "--execute", action="store_true", help="scroll, open replays, and collect cached files"
    )
    parser.add_argument("--first", type=int, default=1, help="first row from the top (inclusive)")
    parser.add_argument("--last", type=int, help="last row from the top (inclusive)")
    parser.add_argument("--since", type=Path, help="previous collection to compare after playback")
    parser.add_argument(
        "--resume", type=Path, help="interrupted playback directory at the same list position"
    )
    parser.add_argument("--workspace", type=Path, default=Path.home() / "workspace")
    args = parser.parse_args()
    if args.first < 1 or (args.last is not None and args.last < args.first):
        parser.error("invalid replay range")
    if not args.execute and (args.first != 1 or args.last is not None or args.since or args.resume):
        parser.error("--first, --last, --resume and --since require --execute")
    try:
        resume = None
        if args.resume:
            resume = [r for _, r in storage.lines((args.resume / "rows.jsonl").read_bytes())]
        with Desktop() as ui:
            if not (args.execute or args.scan):
                view = rows(ui.capture(passive=True))
                validate_view(view)
                print(
                    storage.encode(
                        {"foreground": ui.active, "visible_rows": len(view), "input": False}
                    )
                )
                return 0
            root = collect.default_record_dir() if args.execute else None
            if root and not root.is_dir():
                raise Stopped("cannot find the local replay cache")
            if (
                args.since
                and not (
                    args.since / "cache-index.jsonl" if args.since.is_dir() else args.since
                ).is_file()
            ):
                raise Stopped("missing previous index")
            print(
                "Focus the Seer history list. Move the mouse or switch windows to stop.", flush=True
            )
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                ui.capture(passive=True)
                if ui.active:
                    break
                time.sleep(0.45)
            if not ui.active:
                raise Stopped("Seer was not foregrounded")
            time.sleep(1)
            now = datetime.now().astimezone()
            folder = (
                args.workspace / "runs/seer-trace" / now.strftime("%Y-%m-%d_%H%M%S_%f_playback")
            )
            folder.mkdir(parents=True, mode=0o700)
            print("Report", folder, flush=True)
            with (folder / "rows.jsonl").open("x", encoding="utf-8") as log:

                def report(event):
                    record = storage.encode(
                        {"at": datetime.now().astimezone().isoformat(), **event}
                    )
                    print(record, file=log, flush=True)
                    print(record, flush=True)

                def handle(n, view, item):
                    requested = (
                        args.execute and args.first <= n and (args.last is None or n <= args.last)
                    )
                    report({"row": n, "stamp_sha256": item.key, "requested": requested})
                    if requested:
                        report({"row": n, **open_replay(ui, view, item, root)})

                try:
                    total = walk(ui, handle, resume)
                    report({"rows_seen": total, "reached_end": True, "resumed": bool(resume)})
                except (Stopped, KeyboardInterrupt):
                    report({"reached_end": False})
                    raise
        if args.execute:
            summary = collect.collect(root, args.workspace, args.since)
            print(storage.encode(summary))
            return int(bool(summary["unparsed"]))
        return 0
    except (Stopped, OSError, ValueError, KeyboardInterrupt) as exc:
        print("Stopped", exc if not isinstance(exc, OSError) else exc.strerror, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
