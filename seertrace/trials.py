"""Reproducible private trial cards and operator notes. No game control."""

from datetime import datetime

from .model import CONTEXT, SIDES, SPLITS, action, event, integer, keys, label, trajectory
from .storage import check, decode, digest


def plan(raw):
    config = decode(raw)
    keys(
        config,
        (
            "schema",
            "experiment",
            "mode",
            "region",
            "client_version",
            "rules",
            "sides",
            "repetitions",
            "first_host",
            "split",
        ),
    )
    check(config["schema"] == "seertrace.private-plan/v1", "unsupported trial plan")
    check(config["first_host"] in SIDES and config["split"] in SPLITS, "invalid host or split")
    for key in ("experiment", "mode", "region", "client_version"):
        label(config[key])
    check(isinstance(config["rules"], list), "rules must be a list")
    for rule in config["rules"]:
        label(rule)
    integer(config["repetitions"], 1)
    keys(config["sides"], SIDES)
    for side in SIDES:
        card = config["sides"][side]
        keys(card, ("team", "script"), ("suit_id", "title_id"))
        for key in ("suit_id", "title_id"):
            if key in card:
                integer(card[key])
        for key in ("team", "script"):
            check(isinstance(card[key], list) and card[key], "need a team and an action script")
        for pet in card["team"]:
            keys(pet, ("pet_id", "level", "skills", "build"))
            integer(pet["pet_id"], 1)
            integer(pet["level"], 1)
            check(isinstance(pet["skills"], list) and pet["skills"], "need skill ids")
            for skill in pet["skills"]:
                integer(skill, 1)
            check(isinstance(pet["build"], dict), "expected a build description")
        last = -1
        for step in card["script"]:
            keys(step, ("turn", "choice"))
            check(integer(step["turn"]) > last, "script turns must increase")
            last = step["turn"]
            action(step["choice"])
    return config


def trial_key(fingerprint, number):
    return f"private/{fingerprint}/{number}"


def schedule(raw, side):
    config = plan(raw)
    fingerprint = digest(raw)
    start = SIDES.index(config["first_host"])
    for n in range(1, config["repetitions"] + 1):
        yield dict(
            schema="seertrace.card/v1",
            experiment=config["experiment"],
            trial=n,
            match_id=trial_key(fingerprint, n),
            plan_sha256=fingerprint,
            room_creator=SIDES[(start + n - 1) % 2],
            side=side,
            mode=config["mode"],
            region=config["region"],
            client_version=config["client_version"],
            rules=config["rules"],
            split=config["split"],
            **config["sides"][side],
        )


def notes(blobs, sources):
    raw = decode(blobs["input"])
    keys(
        raw,
        ("schema", "origin", "perspective", "split", "turns", *CONTEXT),
        ("trial", "match_id", "host", "room_creator", "private_agreed"),
    )
    check(raw["schema"] == "seertrace.notes/v1", "expected seertrace.notes/v1")
    origin = raw["origin"]
    context = {k: raw[k] for k in (*CONTEXT, "perspective")}
    check(raw["perspective"] in (*SIDES, "observer"), "invalid perspective")
    for role in ("host", "room_creator"):
        if raw.get(role) is not None:
            check(raw[role] in SIDES, f"unknown {role} side")
            context[role] = raw[role]
    if raw["played_at"] is not None:
        check(datetime.fromisoformat(raw["played_at"]).tzinfo is not None, "need a UTC offset")
    if origin == "private_live":
        check(raw.get("private_agreed") is True and "plan" in blobs, "expected agreed private plan")
    if "plan" in blobs:
        check(
            origin in ("private_live", "unity_replay_view"), "plan only applies to private matches"
        )
        config = plan(blobs["plan"])
        n = integer(raw["trial"], 1)
        check(n <= config["repetitions"], "trial outside plan")
        for key in ("mode", "region", "client_version", "split"):
            check(config[key] == raw[key], f"plan mismatch at {key}")
        context["trial"] = n
        match_id = trial_key(sources["plan"]["sha256"], n)
        check(raw.get("match_id", match_id) == match_id, "trial id mismatch")
    else:
        check("trial" not in raw, "trial needs a plan")
        match_id = raw["match_id"]

    turns = []
    for i, row in enumerate(raw["turns"]):
        keys(row, ("turn", "order", "events"), ("server_round",))
        events = []
        for j, note in enumerate(row["events"]):
            keys(
                note, ("kind", "side", "data", "basis"), ("second", "frame", "part", "read_second")
            )
            ref = {"asset": "input", "path": f"/turns/{i}/events/{j}"}
            ref.update(
                {k: note[k] for k in ("second", "frame", "part", "read_second") if k in note}
            )
            events.append(event(note["kind"], note["side"], note["data"], ref, note["basis"]))
        turns.append(row | {"events": events})
    yield trajectory("notes", origin, sources, match_id, turns, raw["split"], **context)
