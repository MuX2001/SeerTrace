"""Synthetic private listings and replay transfers. No network or user files."""

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from seertrace import accounts, exports, history, pipeline, storage
from seertrace.__main__ import main
from tests.test_unity import A, B, fixture, words

ACCOUNT = accounts.Account("BETA", B, "dummy_password")
REFERENCE = f"2001_09_09/{A}_{B}_1000000000".encode()


def listed(ref=REFERENCE, *, winner=B, mode=1, me=B, foe=A):
    body = ref.ljust(50, b"\0") + words(mode, 1, 1000000100, winner, me, foe)
    body += words(*range(20))
    for n in ((2, 3) if mode == 9 else (3, 6)) * 2:
        body += words(2 * n) + words(101, 0) * n
    return body


class ListingTests(unittest.TestCase):
    def test_empty_duplicate_unknown_winner_and_redaction(self):
        def index(raw):
            return pipeline.ingest("cn-history", {"input": raw})[0]

        self.assertEqual(index(words(0))["entries"], [])
        listing = index(words(3) + listed() + listed(winner=A) + listed(b"", winner=0))
        entries = listing["entries"]
        self.assertEqual([e["name_occurrences"] for e in entries], [2, 2, None])
        self.assertEqual([e["result"] for e in entries], ["win", "loss", None])
        self.assertEqual(entries[0]["opponent"]["parts"], list(range(15, 20)))
        self.assertNotIn(str(A), storage.encode(listing))
        self.assertNotIn(str(B), storage.encode(listing))
        self.assertEqual(pipeline.summarize([listing])["match_keys"], 0)
        for data in (b"", words(0) + b"x", words(2) + listed(), words(1) + listed()[:-1]):
            with self.assertRaises(ValueError):
                index(data)

    def test_target_restrictions(self):
        (row,) = exports.read_history(words(1) + listed())
        self.assertIsNotNone(history._target(row))
        for change in (
            {"video": b"../elsewhere"},
            {"video": b"https://invalid"},
            {"video": REFERENCE.replace(b"2001", b"2002")},
            {"foe": 123},
            {"totalTurn": 0xFFFFFFFF},
            {"mode": 254},
        ):
            self.assertIsNone(history._target(row | change))
        with self.assertRaises(ValueError):
            history._get(Mock(), row, "../0")

    @patch("seertrace.history.time.sleep")
    def test_bounded_transfer_no_redirect_or_url_in_error(self, delay):
        opener = Mock()
        opener.open.side_effect = HTTPError("private", 302, "moved", {}, None)
        (row,) = exports.read_history(words(1) + listed())
        self.assertEqual(history._get(opener, row, "bp"), (None, "http_302"))
        opener.open.assert_called_once()
        self.assertIsNone(history._NoRedirect().redirect_request(None, None, None))
        opener.open.side_effect = TimeoutError("private")
        self.assertEqual(history._get(opener, row, "0"), (None, "transfer_error"))
        self.assertEqual(opener.open.call_count, 3)


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = self.root / "data/seer-trace"
        self.errors = self.enterContext(redirect_stderr(io.StringIO()))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.query = self.enterContext(
            patch.object(history, "_listing", return_value=words(1) + listed())
        )
        self.files = fixture()
        self.transfer = self.enterContext(patch.object(history, "_get", side_effect=self.get))

    def get(self, opener, row, part):
        return (self.files[part], None) if part in self.files else (None, "http_404")

    def run_batch(self, **kwargs):
        return history.acquire(ACCOUNT, self.root, **kwargs)

    def test_command_preview_acquisition_offline_rebuild_and_redaction(self):
        env = self.root / ".env"
        env.write_text(f"SEER_BETA_ID={B}\nSEER_BETA_PASSWORD={ACCOUNT.password}\n")
        env.chmod(0o600)
        args = ["history", "--workspace", str(self.root)]
        use = args + ["--account", "beta", "--env-file", str(env)]
        self.assertEqual(main(use), 0)
        self.query.assert_not_called()
        self.assertEqual(main(use + ["--execute"]), 0)
        self.query.assert_awaited_once_with(ACCOUNT)
        self.assertEqual(self.transfer.call_count, 4)
        (run,) = (self.root / "runs/seer-trace").iterdir()
        self.assertEqual(main(args + ["--verify", str(run)]), 0)
        self.assertEqual(self.query.await_count, 1)
        (result,) = history._read_lines(run / "results.jsonl")
        self.assertEqual(result["local_side"], "enemy")
        self.assertEqual(result["status"], "verified")
        self.assertTrue(result["winner_marker_agree"])
        texts = [self.errors.getvalue(), self.output.getvalue()]
        texts.extend(p.read_text() for p in run.rglob("*") if p.is_file())
        for secret in (str(A), str(B), ACCOUNT.password, REFERENCE.decode()):
            self.assertFalse(any(secret in text for text in texts))
        (run / "trajectories.jsonl").write_bytes(b"")
        self.assertEqual(main(args + ["--verify", str(run)]), 2)

    def test_resume_only_missing_after_new_listing(self):
        self.files.pop("1")
        partial, report = self.run_batch()
        self.assertEqual(report["replays"], {"partial": 1})
        self.assertEqual((partial / "trajectories.jsonl").read_bytes(), b"")
        with (partial / "parts.jsonl").open("ab") as log:
            log.write(b'{"reference":')
        with self.assertRaises(ValueError):
            history._review(partial, self.data, verify=True)
        self.transfer.reset_mock()
        self.files = fixture()
        ready, report = self.run_batch(resume=partial)
        self.assertEqual(report["replays"], {"verified": 1})
        self.assertEqual(self.transfer.call_count, 1)
        self.assertEqual(self.transfer.call_args.args[2], "1")
        self.assertEqual(history._review(ready, self.data, verify=True), report)
        self.query.return_value = words(0)
        empty, report = self.run_batch(resume=ready)
        self.assertEqual(report["rows"], 0)
        self.assertEqual(self.transfer.call_count, 1)
        self.assertEqual((empty / "results.jsonl").read_bytes(), b"")

    def test_unknown_duplicate_wrong_owner_and_list_only(self):
        self.query.return_value = words(3) + listed() * 2 + listed(b"/wrong")
        out, report = self.run_batch()
        self.assertEqual(report["replays"], {"duplicate": 2, "unsupported": 1})
        out, report = self.run_batch(list_only=True)
        self.assertEqual(report["replays"], {"listed": 3})
        self.assertEqual(history._review(out, self.data, verify=True), report)
        self.query.return_value = words(1) + listed(me=A, foe=B)
        with self.assertRaisesRegex(ValueError, "account mismatch"):
            self.run_batch()
        self.transfer.assert_not_called()

    def test_mismatched_draft_participants_and_bad_parts_do_not_count(self):
        self.query.return_value = words(1) + listed().replace(words(101, 0), words(104, 0), 1)
        self.assertEqual(self.run_batch()[1]["replays"], {"mismatch": 1})
        self.query.return_value = words(1) + listed(
            REFERENCE.replace(str(A).encode(), b"123"), foe=123
        )
        self.assertEqual(self.run_batch()[1]["replays"], {"mismatch": 1})
        self.files["1"] = b"truncated"
        self.assertEqual(self.run_batch()[1]["replays"], {"unparsed": 1})

    def test_small_roster_and_unassigned_outcome(self):
        self.query.return_value = words(1) + listed(mode=9, winner=0)
        self.files = fixture(size=3)
        out, report = self.run_batch()
        self.assertEqual(report["replays"], {"verified": 1})
        self.assertEqual(report["results"], {"unknown": 1})
        self.assertIsNone(history._read_lines(out / "results.jsonl")[0]["winner_marker_agree"])
