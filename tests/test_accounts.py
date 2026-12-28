"""Local inventory and CLI checks use only disposable, invented credentials."""

import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from seertrace import accounts
from seertrace.__main__ import main

EXAMPLE = r"""
# Full-line comments only. Shell syntax is data.
SEER_PAIRS=A:B, C:D
SEER_A_ID=12345601
SEER_A_PASSWORD="  \$foo #=密  "
SEER_B_ID=12345602
SEER_B_PASSWORD=abc=#123
SEER_C_ID=12345603
SEER_C_PASSWORD='$(false)'
SEER_D_ID=12345604
SEER_D_PASSWORD=secret
"""


class AccountsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / ".env"
        self.file.write_text(EXAMPLE, encoding="utf-8-sig")
        self.file.chmod(0o600)

    def test_quotes_literals_and_redaction(self):
        with patch.dict(os.environ, {"SEER_D_PASSWORD": "unchanged"}):
            inventory, defaults = accounts.inventory(self.file)
            self.assertEqual(os.environ["SEER_D_PASSWORD"], "unchanged")
        first, second = accounts.select(inventory, defaults)
        self.assertEqual([p.label for p in (first, second)], ["A:B", "C:D"])
        self.assertEqual(first.host.password, "  \\$foo #=密  ")
        self.assertEqual(first.guest.password, "abc=#123")
        self.assertEqual(second.host.password, "$(false)")
        self.assertNotIn("123456", repr(inventory))
        self.assertNotIn("secret", repr(second))
        self.assertEqual(accounts.select(inventory, ["b:a"])[0].host, first.guest)

    def test_reject_partial_or_ambiguous_inventory(self):
        for text in (
            EXAMPLE + "SEER_A_ID=12345605",
            EXAMPLE + "SEER_E_PASSWORD=secret",
            EXAMPLE.replace("12345604", "12345601"),
            EXAMPLE.replace("12345604", "123456invalid"),
            EXAMPLE.replace("secret", ""),
            EXAMPLE.replace("secret", "'secret"),
            EXAMPLE + "secret",
            EXAMPLE + "SEER_F_PASS=secret",
        ):
            self.file.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                accounts.inventory(self.file)
            self.assertNotIn("123456", str(caught.exception))
            self.assertNotIn("secret", str(caught.exception))

    @unittest.skipUnless(os.name == "posix", "requires POSIX permission bits")
    def test_reject_readable_by_others(self):
        self.file.chmod(stat.S_IRUSR | stat.S_IRGRP)
        with self.assertRaisesRegex(ValueError, "chmod 600"):
            accounts.inventory(self.file)

    def cli(self, *args, code=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch("seertrace.online.game_server") as gateway,
            redirect_stderr(stderr),
            redirect_stdout(stdout),
        ):
            self.assertEqual(main(["rooms", "--env-file", str(self.file), *args]), code)
            gateway.assert_not_called()
        for value in ("123456", "secret", "abc=#123"):
            self.assertNotIn(value, stdout.getvalue() + stderr.getvalue())
        if code:
            self.assertTrue(stderr.getvalue())
        else:
            return json.loads(stdout.getvalue())

    def test_offline_list_and_plans(self):
        self.assertEqual(self.cli("--list")["accounts"], ["A", "B", "C", "D"])
        self.assertEqual(self.cli()["pairs"], ["A:B", "C:D"])
        chosen = self.cli("--pair", "a:c", "--pair", "d:b")
        self.assertEqual(chosen["pairs"], ["A:C", "D:B"])
        self.assertFalse(chosen["execute"])

    def test_invalid_or_implicit_batch_never_connects(self):
        self.cli("--execute", code=2)
        self.cli("--execute", "--list", code=2)
        self.cli("--execute", "--all", "--duration", "-1", code=2)
        self.cli("--execute", "--all", "--interval", "0", code=2)
        for bad in ("A:A", "A:B:C", "C:X", "A:D", "B:C"):
            self.cli("--execute", "--pair", "A:B", "--pair", bad, code=2)
