"""Battle evidence, paired rooms, private trial planning and calibration."""

import argparse
import sys
from pathlib import Path
from subprocess import CalledProcessError

from . import (
    cache,
    calibration,
    collect,
    history,
    library,
    model,
    order,
    pipeline,
    report,
    rooms,
    storage,
    trials,
)


def _parser():
    parser = argparse.ArgumentParser(prog="seertrace", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    rooms.add_parser(commands)
    history.add_parser(commands)
    library.add_parser(commands)
    report.add_parser(commands)
    gather = commands.add_parser(
        "collect", help="archive cached Unity replays and write a review run"
    )
    gather.add_argument(
        "root", nargs="?", type=Path, help="defaults to current WSL user's Windows client"
    )
    gather.add_argument("--workspace", type=Path, default=Path.home() / "workspace")
    gather.add_argument(
        "--since", type=Path, help="compare with a previous run directory or cache-index.jsonl"
    )
    discover = commands.add_parser("discover", help="inventory downloaded Unity replay groups")
    discover.add_argument("root", type=Path)
    discover.add_argument(
        "--archive", type=Path, help="store all cache parts privately, including unparsed groups"
    )
    archived = commands.add_parser(
        "from-index", help="parse the private archive without using the client"
    )
    archived.add_argument("index", type=Path)
    archived.add_argument("--archive", type=Path, required=True)
    archived.add_argument("--group", help="one key from discover")
    run = commands.add_parser("ingest", help="emit JSON Lines to stdout")
    run.add_argument("adapter", choices=pipeline.READERS)
    run.add_argument(
        "files", type=Path, nargs="+", help="for astra-field use opening then continuation"
    )
    run.add_argument(
        "--archive", type=Path, help="also store exact input bytes in a private directory"
    )
    run.add_argument("--group", help="one Unity key from discover")
    run.add_argument("--plan", type=Path, help="trial plan for one notes document")
    run.add_argument("--evidence", type=Path, help="one redacted media file for one notes document")
    check = commands.add_parser("verify", help="rebuild original batches and summarize")
    check.add_argument("files", type=Path, nargs="+")
    check.add_argument("--archive", type=Path, required=True)
    study = commands.add_parser(
        "order-study", help="pair archived private views for a scripted turn"
    )
    study.add_argument("plan", type=Path)
    study.add_argument("files", type=Path, nargs="+")
    study.add_argument("--turn", type=int, required=True)
    study.add_argument("--archive", type=Path, required=True)
    schedule = commands.add_parser("schedule", help="print one participant's planned trials")
    schedule.add_argument("plan", type=Path)
    schedule.add_argument("--side", required=True, choices=model.SIDES)
    export = commands.add_parser("project", help="project one trace for seerjax.replay")
    export.add_argument("trace", type=Path)
    export.add_argument(
        "--native-fields",
        action="store_true",
        help="include tentative Unity skill/item fields in file order",
    )
    hp = commands.add_parser("field-hp", help="test HP display hypotheses on the Astra segment")
    hp.add_argument("trace", type=Path)
    hp.add_argument("--limit", type=int, default=3000)
    return parser


def _batches(args):
    if args.plan or args.evidence:
        storage.check(
            args.adapter == "notes" and len(args.files) == 1,
            "--plan and --evidence apply to a single notes file",
        )
    if args.adapter == "unity":
        storage.check(len(args.files) == 1, "expected one cache root")
        yield from cache.groups(args.files[0], args.group)
        return
    storage.check(not args.group, "--group applies to Unity")
    if args.adapter == "astra-field":
        storage.check(len(args.files) == 2, "expected opening and continuation")
        yield {"opening": args.files[0].read_bytes(), "continuation": args.files[1].read_bytes()}
        return
    for path in args.files:
        role = "turns" if args.adapter == "astra-previews" else "input"
        blobs = {role: path.read_bytes()}
        if args.plan:
            blobs["plan"] = args.plan.read_bytes()
        if args.evidence:
            blobs["evidence"] = args.evidence.read_bytes()
        yield blobs


def run(args):
    if args.command == "collect":
        return [
            collect.collect(args.root or collect.default_record_dir(), args.workspace, args.since)
        ]
    if args.command == "discover":
        index = []
        for blobs in cache.groups(args.root):
            if args.archive:
                storage.archive(args.archive, blobs)
            index.append(pipeline.describe(blobs))
        return index
    if args.command == "from-index":
        return pipeline.from_index(
            [r for _, r in storage.lines(args.index.read_bytes())], args.archive, args.group
        )
    if args.command == "ingest":
        batches = list(_batches(args))
        records = [r for blobs in batches for r in pipeline.ingest(args.adapter, blobs)]
        pipeline.summarize(records)
        if args.archive:
            for blobs in batches:
                storage.archive(args.archive, blobs)
        return records
    if args.command in ("verify", "order-study"):
        records = [r for path in args.files for _, r in storage.lines(path.read_bytes())]
        report = pipeline.verify(records, args.archive)
        if args.command == "order-study":
            return [order.study(args.plan.read_bytes(), records, args.turn)]
        return [report]
    if args.command == "schedule":
        return trials.schedule(args.plan.read_bytes(), args.side)
    trace = storage.decode(args.trace.read_bytes())
    if args.command == "project":
        return [calibration.project(trace, native_fields=args.native_fields)]
    return [calibration.field_hp(trace, args.limit)]


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        if args.command == "report":
            return report.main(args)
        if args.command == "rooms":
            return rooms.main(args)
        if args.command == "history":
            return history.main(args)
        if args.command == "library":
            return library.main(args)
        for row in run(args):
            print(storage.encode(row))
            if args.command == "collect" and row["unparsed"]:
                return 1
    except OSError as exc:
        print(f"seertrace: {exc.strerror}", file=sys.stderr)
        return 2
    except (CalledProcessError, ValueError, TypeError, IndexError, KeyError, AttributeError) as exc:
        print(f"seertrace: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
