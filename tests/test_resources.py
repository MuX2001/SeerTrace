"""Synthetic private inventory tests. No real account or network access."""

import asyncio
import base64
import io
import struct
import unittest
from contextlib import redirect_stdout
from unittest.mock import AsyncMock, Mock, patch

from seertrace import inventory, resources
from seertrace.resource_audit import compare, variant_set
from seertrace.resource_rules import Rules
from seertrace.storage import decode, digest, encode


def words(*args):
    return struct.pack(f">{len(args)}I", *args)


def build(key):
    raw = bytearray(342)
    raw[:4] = words(123)
    raw[36:40] = words(100)
    raw[104:116] = words(1, 10001, 0)
    raw[148:152] = words(key)
    return bytes(raw)


class Fake:
    uid = 880000001
    alias = "ONE"
    problem = None

    def __init__(self):
        self.calls = []

    async def _request(self, name, cmd, args):
        self.calls.append(cmd)
        if cmd == 43706:
            return words(1) + build(1) + words(0)
        if cmd == 2301:
            return build(resources.word(args))
        if cmd == 2303:
            return words(2, 123, 0, 1, 100, 123, 0, 2, 100)
        if cmd == 45543:
            return words(1, 123, 2, 0, 100)
        if cmd == 41921:
            return words(1, 1, 1) + b"!" * 64 + words(1) + bytes(116) + b"@" * 256 + bytes(8)
        if cmd == 2051:
            return words(self.uid) + bytes(82)
        if cmd == 2052:
            return words(self.uid) + bytes(21) + words(2) + bytes(24)
        if cmd in (2361, 46160, 42399):
            return words(0)
        raise AssertionError("unapproved command")


def capture(fake, previous=None):
    buf = io.StringIO()
    with patch("asyncio.sleep", new=AsyncMock()), redirect_stdout(io.StringIO()):
        asyncio.run(resources.collect(fake, buf, previous=previous))
    return buf.getvalue().encode()


def load(*segments):
    return inventory.load([Mock(**{"read_bytes.return_value": raw}) for raw in segments])


@unittest.skipUnless(
    (resources.REFS / "PySeer-main/app/seer/petinfo.py").is_file(), "optional PySeer parser"
)
class SnapshotTests(unittest.TestCase):
    def test_queries_projection_identity_and_zero(self):
        fake = Fake()
        raw = capture(fake)
        self.assertEqual(
            set(fake.calls), {43706, 2303, 2361, 45543, 2301, 46160, 2051, 2052, 41921, 42399}
        )
        for private in (str(fake.uid), "!!!!", "@@@@"):
            self.assertNotIn(private.encode(), raw)
        self.assertNotIn(base64.b64encode(b"@" * 24), raw)
        s = load(raw)
        self.assertEqual(s["roster"], {1: 123, 2: 123})
        self.assertEqual(s["details"][1]["skills"][0], {"id": 10001, "pp": 0})
        self.assertIsNone(s["items"][300011])
        self.assertEqual(s["profiles"]["title"]["title"], 0)
        self.assertEqual(s["locations"][1]["location"], "active")
        self.assertEqual(s["locations"][2]["location"], "storage")
        self.assertTrue(all(s["comparisons"][0].values()))
        other = Fake()
        other.alias = "TWO"
        t = load(capture(other))
        self.assertEqual(t["roster"], s["roster"])
        self.assertNotEqual(t["alias"], s["alias"])
        with self.assertRaisesRegex(ValueError, "after completion"):
            load(raw, capture(other))

    def test_missing_build_and_extension(self):
        rows = capture(Fake()).splitlines(True)
        details = [i for i, r in enumerate(rows) if decode(r).get("cmd") == 2301]
        part = b"".join(rows[: details[1]])
        s = load(part)
        self.assertFalse(s["closed"])
        self.assertNotIn(2, s["details"])
        self.assertIn(2, s["roster"])
        fake = Fake()
        rest = capture(fake, previous=s)
        self.assertEqual(fake.calls.count(2301), 1)
        complete = load(part, rest)
        self.assertEqual(len(complete["details"]), 2)
        self.assertEqual(complete["sources"][2]["segment"], 2)
        self.assertTrue(complete["closed"])
        with self.assertRaisesRegex(ValueError, "broken snapshot"):
            load(rest)
        with self.assertRaisesRegex(ValueError, "different account"):
            load(part, rest.replace(b'"alias":"ONE"', b'"alias":"TWO"'))
        with self.assertRaisesRegex(ValueError, "missing details"):
            load(part + b"".join(rows[details[1] + 1 :]))

    def test_bad_page_corrupt_or_mismatched_detail(self):
        with self.assertRaisesRegex(ValueError, "table size"):
            resources.table(46160, words(14, 1))
        with self.assertRaisesRegex(ValueError, "short pet"):
            resources.pet(build(1)[:-1])
        with self.assertRaisesRegex(ValueError, "unexpected bag tail"):
            resources.bags(words(0, 0, 1))
        rows = [decode(r) for r in capture(Fake()).splitlines()]
        target = next(r for r in rows if r.get("cmd") == 2301)
        target["body"] = base64.b64encode(build(3)).decode()
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            load(encode_lines(rows))
        target["sha256"] = digest(build(3))
        with self.assertRaisesRegex(ValueError, "inconsistent pet"):
            load(encode_lines(rows))
        rows = [r for r in rows if r.get("cmd") != 45543]
        with self.assertRaisesRegex(ValueError, "missing inventory table"):
            load(encode_lines(rows))


def encode_lines(rows):
    return "\n".join(map(encode, rows)).encode()


class MappingTests(unittest.TestCase):
    def test_variants_order_width_and_overlap(self):
        row = {"effects": [[4, [1, 2]], [4, [2, 1]]], "bad_width": []}
        variants = variant_set(row)
        self.assertEqual(len(variants), 2)
        self.assertFalse(variant_set({**row, "bad_width": [4]}))
        self.assertEqual(
            compare(variants, {(4, (2, 1)), (5, ())}),
            {"first": 2, "second": 2, "union": 3, "both": 1, "first_only": 1, "second_only": 1},
        )

    def test_soul_requires_species_effect_and_unique_arguments(self):
        rules = Rules.__new__(Rules)
        rules.pets = {"8": {"soulmarks": [100, 101]}, "9": {"soulmarks": []}}
        rules.icons = {(8, 100): {}, (8, 101): {}}
        rules.bindings = {"100": {"effect": 77, "args": [1]}, "101": {"effect": 77, "args": [2]}}
        rules.soul_rules = {(8, 100): {"rule": "model"}}
        ef = {"effectID": 77, "a": [1] + [0] * 7, "status": 5}

        def match(**kwargs):
            return rules.souls({"id": 8, "effects": [{**ef, **kwargs}]})

        self.assertEqual(match()[0]["soul_id"], 100)
        self.assertEqual(match()[0]["rule"], "model")
        self.assertEqual(match(status=1), [])
        self.assertEqual(match(a=[0] * 8)[0]["match"], "arguments_differ")
        self.assertEqual(rules.souls({"id": 9, "effects": [ef]})[0]["match"], "no_binding")
        rules.bindings["101"]["args"] = [1]
        self.assertEqual(match()[0]["match"], "ambiguous")
        rules.pets["8"]["soulmarks"] = [101]
        rules.bindings["101"]["args"] = None
        self.assertEqual(match()[0]["match"], "arguments_unknown")


if __name__ == "__main__":
    unittest.main()
