"""Local, non-executable account inventory for paired experiments."""

import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

_ALIAS = r"[A-Z][A-Z0-9_]{0,31}"
_KEY = re.compile(rf"SEER_({_ALIAS})_(ID|PASSWORD)")


@dataclass(frozen=True)
class Account:
    alias: str
    uid: int = field(repr=False)
    password: str = field(repr=False)


@dataclass(frozen=True)
class Pair:
    host: Account
    guest: Account

    @property
    def label(self):
        return f"{self.host.alias}:{self.guest.alias}"


def _settings(path: Path):
    # Never source a user file or export passwords to the process environment.
    try:
        with path.open(encoding="utf-8-sig") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("expected a regular account file")
            if os.name == "posix" and info.st_mode & 0o077:
                raise ValueError("account file is not private, use chmod 600")
            lines = stream.readlines()
    except (UnicodeError, OSError):
        raise ValueError("cannot read UTF-8 account file, see .env.example") from None
    settings = {}
    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", key):
            raise ValueError(f"invalid assignment on line {number}")
        if not key.startswith("SEER_"):
            continue
        if key in settings or (key != "SEER_PAIRS" and not _KEY.fullmatch(key)):
            raise ValueError(f"duplicate or unknown account setting on line {number}")
        if value.startswith(("'", '"')):
            if len(value) < 2 or value[0] != value[-1]:
                raise ValueError(f"unclosed quote on line {number}")
            value = value[1:-1]
        if "\0" in value:
            raise ValueError(f"invalid character on line {number}")
        settings[key] = value
    return settings


def inventory(path: Path):
    settings = _settings(path)
    pairs = settings.pop("SEER_PAIRS", "")
    accounts = {}
    ids = set()
    for key in settings:
        alias = _KEY.fullmatch(key)[1]
        if alias in accounts:
            continue
        uid = settings.get(f"SEER_{alias}_ID", "")
        password = settings.get(f"SEER_{alias}_PASSWORD", "")
        if not re.fullmatch("[1-9][0-9]{0,9}", uid) or int(uid) > 0xFFFFFFFF or not password:
            raise ValueError(f"need a numeric ID and nonempty password for {alias}")
        account = Account(alias, int(uid), password)
        if account.uid in ids:
            raise ValueError(f"duplicate account ID for {alias}")
        ids.add(account.uid)
        accounts[alias] = account
    if not accounts:
        raise ValueError("empty account file, see .env.example")
    return accounts, pairs.split(",") if pairs else []


def select(accounts: dict[str, Account], labels: list[str]) -> list[Pair]:
    """Validate the complete batch before opening any connection."""
    selected = []
    seen = set()
    for label in labels:
        names = [part.strip().upper() for part in label.split(":")]
        if len(names) != 2 or any(name not in accounts for name in names):
            raise ValueError("expected two configured aliases per pair, HOST:GUEST")
        for name in names:
            if name in seen:
                raise ValueError(f"{name} cannot occupy two seats in a batch")
            seen.add(name)
        selected.append(Pair(accounts[names[0]], accounts[names[1]]))
    if not selected:
        raise ValueError("specify --pair HOST:GUEST or configure SEER_PAIRS")
    return selected
