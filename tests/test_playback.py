"""Synthetic controls and polling sequences. Tests never send real input."""

import unittest
from unittest.mock import Mock, patch

from seertrace import playback as p
from seertrace.desktop import Stopped


def pixel(frame, x, y, level=225):
    frame[3 * (1600 * y + x) + 2] = level


def fake_list():
    frame = bytearray(1600 * 900 * 3)
    for x, y in [(103, 32), (116, 20), (290, 24), (316, 40), (295, 41)]:
        pixel(frame, x, y)
    pixel(frame, 1545, 111, 145)
    for n, center in enumerate([218, 376, 533, 691]):
        y = center - 14
        for x, offsets in {
            1386: [0, 1, 10, 18, 26],
            1481: [3, 7, 20],
            1492: [12],
            1501: [5],
            1510: [18, 28],
        }.items():
            for offset in offsets:
                pixel(frame, x, y + offset)
        # Four different strips of fictitious timestamp ink.
        for x in range(1170 + 10 * n, 1210 + 10 * n):
            for j in range(10):
                pixel(frame, x, center - 15 + j, 128)
                pixel(frame, x, center + 14 + j, 128)
    return frame


class RecognitionTests(unittest.TestCase):
    def test_independent_visual_anchors(self):
        f = fake_list()
        view = p.rows(f)
        p.validate_view(view)
        self.assertEqual([r.y for r in view], [218, 376, 533, 691])
        # Incomplete replay icon, even with an intact Details icon.
        pixel(f, 1492, 376 - 2, 0)
        self.assertEqual(len(p.rows(f)), 3)
        with self.assertRaises(Stopped):
            p.validate_view(p.rows(f))
        pixel(f, 1545, 111, 0)
        self.assertFalse(p.history(f))
        self.assertFalse(p.replay_controls(f))
        self.assertFalse(p.draft_button(f))

    def test_no_click_on_stale_view(self):
        f = fake_list()
        view = p.rows(f)
        ui = Mock()
        pixel(f, 103, 32, 0)
        ui.capture.return_value = f
        with self.assertRaises(Stopped):
            p.move(ui, view, "up")
        ui.input.assert_not_called()

    def test_ambiguous_timestamps_and_missing_overlap(self):
        a, b, c, d = p.rows(fake_list())
        with self.assertRaises(Stopped):
            p.validate_view([a, b, c, p.Row(d.y, a.ink)])
        with self.assertRaises(Stopped):
            p.overlap([a, b], [c, d])
        with self.assertRaises(Stopped):
            p.overlap([a, a], [a, a])
        near = p.Row(280, bytes(k + 2 for k in c.ink))
        self.assertEqual(p.overlap([a, b, c, d], [near, d]), 2)

    def test_visit_each_row_once(self):
        first = p.rows(fake_list())
        last = [
            p.Row(277 + i * 158, first[i + 2].ink if i < 2 else bytes([22] * 318 + [i * 20, 0]))
            for i in range(4)
        ]
        seen = []
        with (
            patch.object(p, "top", return_value=first),
            patch.object(p, "move", side_effect=[(last, 256), (last, 0)]),
        ):
            self.assertEqual(p.walk(None, lambda n, v, r: seen.append(n)), 6)
        self.assertEqual(seen, list(range(1, 7)))

    def test_file_attribution(self):
        old = {("day", "a", "1")}
        self.assertEqual(p.additions(old, old), (None, 0))
        self.assertEqual(p.additions(old, old | {("day", "a", "2")}), ("a", 1))
        for after in [set(), old | {("day", "b", "1"), ("day", "a", "3")}]:
            with self.assertRaises(Stopped):
                p.additions(old, after)

    def test_resume_requires_two_exact_adjacent_rows(self):
        view = p.rows(fake_list())
        records = [
            {"requested": True, "row": 12, "stamp_sha256": view[2].key},
            {"requested": True, "row": 13, "stamp_sha256": view[3].key},
            {"reached_end": False},
        ]
        self.assertEqual(p.resume_anchor(view, records), (9, 13))
        complete = [*records[:2], {"row": 13, "status": "no_new_files"}, records[-1]]
        self.assertEqual(p.resume_anchor(view, complete), (9, 14))
        for conflict in [view[:-1], list(reversed(view)), view * 2]:
            with self.assertRaises(Stopped):
                p.resume_anchor(conflict, records)
        with self.assertRaises(Stopped):
            p.resume_anchor(view, records[:-1] + [{"reached_end": True}])


class Clock:
    now = 1

    def monotonic(self):
        return self.now

    def sleep(self, duration):
        self.now += duration


class UI:
    def __init__(self):
        self.screen = "list"
        self.inputs = []

    def input(self, op, y=None):
        self.inputs.append(op)
        self.screen = {"replay": "bp", "draft": "viewer", "leave": "list"}[op]

    def capture(self):
        return self.screen


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.ui = UI()
        self.view = p.rows(fake_list())
        for key, fn in {
            "time": self.clock,
            "history": lambda f: f == "list",
            "rows": lambda f: self.view if f == "list" else [],
            "draft_button": lambda f: f == "bp",
            "replay_controls": lambda f: f == "viewer",
        }.items():
            self.enterContext(patch.object(p, key, fn))

    def test_cached_requires_exit_and_stable_list(self):
        with patch.object(p, "names", return_value=set()):
            report = p.open_replay(self.ui, self.view, self.view[0], None)
        self.assertEqual(report["status"], "no_new_files")
        self.assertNotIn("group", report)
        self.assertEqual(self.ui.inputs, ["replay", "draft", "leave"])
        self.assertGreater(self.clock.now, 8)

    def test_waits_for_late_files(self):
        def names(_):
            return {("day", "a", str(j)) for j in (range(3) if self.clock.now > 6 else range(1))}

        with (
            patch.object(p, "names", side_effect=names),
            patch.object(p.cache, "groups", return_value=[{}]),
            patch.object(
                p.pipeline, "describe", return_value={"status": "with_marker", "turns": 9}
            ),
        ):
            report = p.open_replay(self.ui, self.view, self.view[0], None)
        self.assertEqual(report["status"], "with_marker")
        self.assertEqual(report["added"], 2)
        self.assertEqual(self.ui.inputs, ["replay", "draft", "leave"])
        self.assertGreater(self.clock.now, 9)

    def test_unknown_screen_never_confirms_or_clicks_back(self):
        with (
            patch.object(p, "names", return_value=set()),
            patch.object(p, "draft_button", return_value=False),
            self.assertRaisesRegex(Stopped, "timed out"),
        ):
            p.open_replay(self.ui, self.view, self.view[0], None)
        self.assertEqual(self.ui.inputs, ["replay"])

    def test_round_files_keep_arriving_after_return_to_history(self):
        def skip_to_list(op, y=None):
            self.ui.inputs.append(op)
            self.ui.screen = {"replay": "bp", "draft": "list"}[op]

        self.ui.input = skip_to_list

        def files(_):
            t = self.clock.now
            return {("day", "a", str(i)) for i in range(0 if t < 2 else (2 if t < 6 else 9))}

        with (
            patch.object(p, "names", side_effect=files),
            patch.object(p.cache, "groups", return_value=[{}]),
            patch.object(
                p.pipeline,
                "describe",
                side_effect=lambda _: (
                    {"status": "with_marker", "turns": 6}
                    if self.clock.now >= 8
                    else {"status": "unparsed"}
                ),
            ),
        ):
            report = p.open_replay(self.ui, self.view, self.view[0], None)
        self.assertEqual(self.ui.inputs, ["replay", "draft"])
        self.assertEqual(report["added"], 9)
        self.assertEqual(report["turns"], 6)
        self.assertFalse(report["exited_viewer"])

    def test_operator_intervention_stops_further_input(self):
        self.ui.capture = Mock(side_effect=["list", "bp", Stopped("operator input")])
        with patch.object(p, "names", return_value=set()), self.assertRaises(Stopped):
            p.open_replay(self.ui, self.view, self.view[0], None)
        self.assertEqual(self.ui.inputs, ["replay"])
