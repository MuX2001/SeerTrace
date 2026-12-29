"""Read source bytes once. Never use a name from a record as a filesystem path."""

import hashlib
import json
import math
import os
import re
from pathlib import Path


def check(condition, message):
    if not condition:
        raise ValueError(message)


def _object(pairs):
    result = {}
    for key, value in pairs:
        check(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def _finite(text):
    value = float(text)
    check(math.isfinite(value), "nonfinite JSON number")
    return value


def decode(raw):
    return json.loads(
        raw.decode("utf-8-sig"),
        object_pairs_hook=_object,
        parse_float=_finite,
        parse_constant=_finite,
    )


def load(path):
    return decode(path.read_bytes())


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    )


def lines(raw):
    for number, row in enumerate(raw.splitlines(), 1):
        try:
            value = decode(row)
            check(isinstance(value, dict), "expected JSON object")
            yield number, value
        except ValueError as exc:
            raise ValueError(f"line {number}: {exc}") from exc


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def manifest(blobs):
    return {role: {"sha256": digest(data), "bytes": len(data)} for role, data in blobs.items()}


def retrieve(root: Path, fingerprint: str):
    check(re.fullmatch("[a-f0-9]{64}", fingerprint), "invalid source digest")
    path = root / fingerprint
    check(not path.is_symlink() and path.is_file(), f"missing regular file {fingerprint}")
    raw = path.read_bytes()
    check(digest(raw) == fingerprint, f"corrupt source {fingerprint}")
    return raw


def archive(root: Path, blobs):
    """Create private, write-once objects. Verify any previously stored object."""
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    for raw in blobs.values():
        fingerprint = digest(raw)
        path = root / fingerprint
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            retrieve(root, fingerprint)
            continue
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
