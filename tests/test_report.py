"""Presentation checks and optional integration checks on the archived 2026-12-29 series."""

import io
import os
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from seertrace import report
from seertrace.__main__ import main
from seertrace.report_data import Duels, Names, history_sample, latest
from seertrace.report_screen import Screen, width

ROOT = os.environ.get("SEERTRACE_REPORT_WORKSPACE")


class ScreenTests(unittest.TestCase):
    def test_mixed_width_color_and_escaping(self):
        self.assertEqual(width("首发 PP"), 7)
        page = Screen("战报", "离线")
        page.row((0, "首发", "teal"), (6, "HP & PP", "text"))
        self.assertTrue(page.text().endswith("  首发  HP & PP"))
        self.assertEqual(re.sub(r"\x1b\[[0-9;]+m", "", page.text(True)), page.text())
        self.assertIn("HP & PP", "".join(ElementTree.fromstring(page.svg()).itertext()))
        with self.assertRaises(ValueError):
            page.row((0, "首发", "text"), (3, "PP", "blue"))
        with self.assertRaises(ValueError):
            page.row((0, "\033[1m", "text"))

    def test_missing_archive_private_error(self):
        with tempfile.TemporaryDirectory() as root:
            for view in ("overview", "battle", "experiment"):
                out, err = io.StringIO(), io.StringIO()
                with redirect_stderr(err), redirect_stdout(out):
                    code = main(["report", view, "--workspace", root])
                self.assertEqual(code, 2)
                self.assertEqual(out.getvalue(), "")
                self.assertNotIn(root, err.getvalue())
                self.assertNotIn("Traceback", err.getvalue())


@unittest.skipUnless(ROOT, "requires the local history, private duels and comparison")
class LocalReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(ROOT)
        cls.names = Names(cls.root)
        cls.duels = Duels(cls.root, latest(cls.root, "duel_evidence"))

    def check_public(self, page):
        plain = page.text()
        self.assertLessEqual(max(map(width, plain.splitlines())), 96)
        self.assertLessEqual(len(plain.splitlines()), 34)
        self.assertIn("离线复核", plain)
        self.assertNotIn("\033", plain)
        svg = page.svg()
        ElementTree.fromstring(svg)
        self.assertNotRegex(
            plain + svg,
            r"ALPHA|BETA|[0-9a-f]{32}|\d{7,}|/home/|\.env|match_id|skill_id|\.json|_calibration",
        )
        return plain

    def test_history_from_archived_parts(self):
        values = history_sample(self.root, latest(self.root, "library"))
        stats, counts, sample = values
        self.assertEqual((len(stats["accounts"]), stats["queries"]), (2, 3))
        self.assertEqual((stats["verified_rows"], stats["unique_matches"]), (60, 40))
        self.assertEqual((stats["unique_turns"], counts["parts"]), (1216, 1336))
        self.assertEqual((counts["end"], counts["confirmed"]), (40, 37))
        self.assertEqual((counts["change"], counts["item_record"]), (786, 101))
        self.assertEqual([m.rounds for m in sample], [7, 21, 30, 43, 49])
        plain = self.check_public(report.overview(self.names, *values))
        for label in ("1,216", "怒雷神裁·雷伊", "万霆神律·雷伊", "胜负未定"):
            self.assertIn(label, plain)

    def test_changes_missing_hp_and_winner(self):
        game = self.duels.game("D3", 1)
        text = self.check_public(report.battle(self.names, game))
        for label in (
            "主动换入",
            "御·幻羽神涤",
            "34 → 34",
            "麻痹、疲惫",
            "181 → ?",
            "乙方由波克尔补位",
            "甲方胜",
        ):
            self.assertIn(label, text)
        self.assertNotIn("181 → 0", text)
        self.assertIn("节选第 2–3 回合", report.battle(self.names, game, 2, 2).text())
        with self.assertRaises(ValueError):
            report.battle(self.names, game, 5)

    def test_all_games_recheck_and_fit(self):
        totals = [0, 0]
        for key in self.duels.sources:
            game = self.duels.game(*key)
            totals[0] += len(game.turns)
            totals[1] += game.parts
            self.check_public(report.battle(self.names, game))
        self.assertEqual(len(self.duels.sources), 118)
        self.assertEqual(totals, [991, 1227])

    def test_study_and_archived_reference(self):
        groups = self.duels.entry_study()
        page = report.experiment(self.names, groups, self.duels.reference())
        text = self.check_public(page)
        self.assertRegex(text, r"灼目天星 +七重沙海 +灼目天星 +5 → 5 +未见技能 +4 局")
        self.assertRegex(text, r"七重沙海 +灼目天星 +七重沙海 +5 → 4 +丧月之夜 +4 局")
        self.assertIn("8 / 8 局", text)
        self.assertRegex(text, r"手选对照.*4 局.*灼目天星 +PP +5 → 4")
        self.assertRegex(text, r"灼目天星剩余 PP +5 +4")
        self.assertRegex(text, r"六项能力等级 +各 \+1 +各 \+2")
        self.assertNotIn("Fight Lab", report.experiment(self.names, groups, None).text())

    def test_incomplete_group_or_changed_settlement_rejected(self):
        with patch.dict(self.duels.sources):
            del self.duels.sources["K3", 4]
            with self.assertRaises(ValueError):
                self.duels.entry_study()
        with (
            patch.dict(self.duels.turns["D3", 1][0], {"blocks": []}),
            self.assertRaises(ValueError),
        ):
            self.duels.game("D3", 1)

    def test_offline_cli_and_exclusive_export(self):
        with tempfile.TemporaryDirectory() as folder:
            svg = Path(folder) / "battle.svg"
            argv = ["report", "battle", "--workspace", ROOT, "--svg", str(svg)]
            with (
                patch("seertrace.accounts.inventory", side_effect=AssertionError),
                patch("socket.socket.connect", side_effect=AssertionError),
                redirect_stdout(io.StringIO()) as out,
                redirect_stderr(io.StringIO()) as err,
            ):
                self.assertEqual(main(argv + ["--color", "always"]), 0)
                saved = svg.read_bytes()
                self.assertEqual(main(argv), 2)
                self.assertEqual(svg.read_bytes(), saved)
                self.assertNotIn(folder, err.getvalue())
            self.assertIn("\033[", out.getvalue())
            self.assertNotIn(b"\033", saved)
