"""Cross-account replay identity and offline reconstruction, using synthetic histories."""

import csv
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from seertrace import history, library, storage
from seertrace.__main__ import main
from seertrace.accounts import Account
from tests.test_history import ACCOUNT, REFERENCE, listed
from tests.test_unity import A, B, fixture, words

ALPHA = Account("ALPHA", A, "private_A")
BETA = ACCOUNT


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.runs = self.root / "runs/seer-trace"
        self.data = self.root / "data/seer-trace"
        self.messages = self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.query = self.enterContext(patch.object(history, "_listing"))
        self.transfer = self.enterContext(patch.object(history, "_get", side_effect=self._get))
        self.files = fixture()
        self.args = ["library", "--workspace", str(self.root)]

    def _get(self, opener, row, part):
        return (self.files[part], None) if part in self.files else (None, "http_404")

    def capture(self, account, *, ref=REFERENCE, winner=B, list_only=False):
        peer = B if account.uid == A else A
        self.query.return_value = words(1) + listed(ref, me=account.uid, foe=peer, winner=winner)
        return history.acquire(account, self.root, list_only=list_only)[0]

    def test_two_sides_duplicate_snapshots_one_match_and_idempotence(self):
        self.capture(ALPHA)
        self.capture(BETA)
        self.capture(BETA)
        self.capture(ALPHA, list_only=True)
        self.assertEqual(main(self.args + ["alpha", "beta"]), 0)
        (out,) = self.runs.glob("*_library")
        report = storage.decode((out / "summary.json").read_bytes())["library"]
        self.assertEqual(report["verified_rows"], 3)
        self.assertEqual(report["repeated_account_rows"], 1)
        self.assertEqual(report["shared_matches"], 1)
        self.assertEqual(report["unique_matches"], 1)
        self.assertEqual(report["unique_turns"], 1)
        self.assertEqual(report["accounts"]["ALPHA"]["loss"], 1)
        self.assertEqual(report["accounts"]["BETA"]["win"], 1)
        self.assertEqual(len(history._read_lines(out / "trajectories.jsonl")), 1)
        (match,) = history._read_lines(out / "catalog.jsonl")
        self.assertEqual(match["accounts"]["BETA"]["local_side"], "enemy")
        self.assertEqual(len(match["accounts"]["BETA"]["seen"]), 2)
        with (out / "accounts.csv").open(encoding="utf-8-sig") as stream:
            self.assertEqual(
                {r["账号"]: r["结果"] for r in csv.DictReader(stream)},
                {"ALPHA": "负", "BETA": "胜"},
            )
        self.assertEqual(len((out / "history.csv").read_text().splitlines()), 2)
        self.assertEqual(main(self.args + ["BETA", "ALPHA"]), 0)
        self.assertEqual(list(self.runs.glob("*_library")), [out])
        self.query.assert_awaited()
        self.assertEqual(self.query.await_count, 4)
        self.assertEqual(main(self.args + ["--verify", str(out)]), 0)
        for path in out.rglob("*"):
            if path.is_file():
                text = path.read_text()
                for secret in (str(A), str(B), ALPHA.password, BETA.password, REFERENCE.decode()):
                    self.assertNotIn(secret, text)
        (out / "catalog.jsonl").write_bytes(b"")
        self.assertEqual(main(self.args + ["--verify", str(out)]), 2)

    def test_distinct_references_identical_bytes_and_similar_but_distinct_games(self):
        a = self.capture(ALPHA)
        b = self.capture(BETA, ref=REFERENCE.replace(b"1000000000", b"1000000001"))
        self.files = fixture(tail=44)
        c = self.capture(BETA, ref=REFERENCE.replace(b"1000000000", b"1000000002"))
        rows, _, _, report = library.aggregate(
            library._sources({"ALPHA": [a], "BETA": [b, c]}), self.data
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(report["shared_matches"], 1)
        self.assertEqual(report["accounts"]["BETA"]["matches"], 2)

    def test_conflicting_outcome_or_changed_bytes_stop_the_merge(self):
        a = self.capture(ALPHA)
        b = self.capture(BETA, winner=A)
        with self.assertRaisesRegex(ValueError, "conflicting winners"):
            library.build(self.root, {"ALPHA": [a], "BETA": [b]})
        self.files = fixture(tail=44)
        c = self.capture(ALPHA)
        with self.assertRaisesRegex(ValueError, "different replay bytes"):
            library.build(self.root, {"ALPHA": [a, c]})

    def test_missing_part_is_reported_and_never_erases_older_verified_match(self):
        self.capture(BETA)
        self.files.pop("1")
        self.capture(BETA)
        self.assertEqual(main(self.args + ["BETA"]), 1)
        (out,) = self.runs.glob("*_library")
        self.assertEqual(history._read_lines(out / "excluded.jsonl")[0]["status"], "partial")
        self.assertEqual(len(history._read_lines(out / "trajectories.jsonl")), 1)

    def test_refresh_validates_entire_selection_then_reuses_parts(self):
        self.capture(BETA)
        self.query.reset_mock()
        self.transfer.reset_mock()
        env = self.root / ".env"
        env.write_text(f"SEER_BETA_ID={B}\nSEER_BETA_PASSWORD=xyz\n")
        env.chmod(0o600)
        args = self.args + ["--env-file", str(env), "--execute", "BETA"]
        self.assertEqual(main(args + ["MISSING"]), 2)
        self.query.assert_not_called()
        self.assertEqual(main(args), 0)
        self.query.assert_awaited_once()
        self.transfer.assert_not_called()

    def test_alias_reassignment_is_rejected(self):
        a = self.capture(ALPHA)
        b = self.capture(Account("ALPHA", B, "dummy"))
        with self.assertRaisesRegex(ValueError, "alias changed owner"):
            library.build(self.root, {"ALPHA": [a, b]})
