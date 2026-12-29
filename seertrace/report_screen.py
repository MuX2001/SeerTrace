"""A small fixed terminal grid shared by ANSI, plain text and standalone SVG."""

import os
import subprocess
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from unicodedata import combining, east_asian_width

from .storage import check

COLUMNS = 94
PALETTE = {
    "text": "#e6eef8",
    "soft": "#a2b5ca",
    "teal": "#54e5c1",
    "blue": "#80baff",
    "orange": "#ffb869",
    "line": "#344860",
}
BACKGROUND = "#0c1421"
PANEL = "#132338"
# Font size and row height, in SVG units. Terminal rows always occupy one line.
SIZES = {
    "brand": (28, 48),
    "title": (43, 68),
    "number": (44, 66),
    "heading": (30, 50),
    "body": (27, 45),
    "note": (25, 40),
    "focus": (29, 54),
    "gap": (0, 24),
    "rule": (0, 27),
}


def width(text):
    return sum(0 if combining(c) else 2 if east_asian_width(c) in "WF" else 1 for c in text)


def _ansi(color, bold):
    rgb = bytes.fromhex(PALETTE[color][1:])
    return f"\033[{'1;' if bold else ''}38;2;{';'.join(map(str, rgb))}m"


class Screen:
    """Each cell starts at a fixed display column, even after mixed CJK/ASCII text."""

    def __init__(self, view, source):
        self.rows = []
        tag = f"{source}   /   离线复核"
        self.row(
            (0, "SeerTrace", "teal"),
            (11, "/", "soft"),
            (14, view, "text"),
            (COLUMNS - width(tag), tag, "soft"),
            kind="brand",
        )
        self.rule()

    def row(self, *cells, kind="body"):
        end = 0
        for col, text, color in cells:
            check(col >= end and text.isprintable() and color in PALETTE, "invalid display cell")
            end = col + width(text)
        check(end <= COLUMNS, "report wider than display")
        self.rows.append((kind, cells))

    def gap(self):
        self.row(kind="gap")

    def rule(self):
        self.row((0, "─" * COLUMNS, "line"), kind="rule")

    def text(self, color=False):
        result = []
        for kind, cells in self.rows:
            pos = 0
            line = ""
            for col, value, tone in cells:
                line += " " * (col - pos)
                bold = kind in ("brand", "number", "title", "heading", "focus") and tone != "soft"
                line += _ansi(tone, bold) + value + "\033[0m" if color else value
                pos = col + width(value)
            result.append("  " + line if line else "")
        return "\n".join(result)

    def svg(self):
        # Place cells independently. The fallback font cannot shift the next column.
        unit, pad = 16, 56
        w = COLUMNS * unit + 2 * pad
        h = sum(SIZES[k][1] for k, _ in self.rows) + 2 * pad
        result = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
            f'<rect width="100%" height="100%" fill="{BACKGROUND}"/>',
            (
                '<g font-family="Consolas, DejaVu Sans Mono, Microsoft YaHei, PingFang SC, '
                'Noto Sans CJK SC, Noto Sans SC, monospace" xml:space="preserve">'
            ),
        ]
        y = pad
        for kind, cells in self.rows:
            size, height = SIZES[kind]
            if kind == "rule":
                result.append(
                    f'<path d="M{pad} {y + height // 2}h{w - 2 * pad}" stroke="{PALETTE["line"]}" stroke-width="2"/>'
                )
            if kind == "focus":
                result.append(
                    f'<rect x="{pad - 18}" y="{y}" width="{w - 2 * pad + 36}" height="{height}" rx="7" fill="{PANEL}"/>'
                )
            if kind != "rule":
                for col, value, tone in cells:
                    x = pad + col * unit
                    baseline = round(y + height / 2 + size * 0.34)
                    if value and set(value) <= {"█", "░"}:
                        # The terminal bar encodes settled HP, never a progress indicator.
                        for i, c in enumerate(value):
                            fill = PALETTE[tone if c == "█" else "line"]
                            result.append(
                                f'<rect x="{x + i * unit}" y="{y + 14}" width="13" height="17" rx="2" fill="{fill}"/>'
                            )
                        continue
                    bold = (
                        kind in ("brand", "number", "title", "heading", "focus") or tone == "orange"
                    )
                    weight = 700 if bold and tone != "soft" else 400
                    result.append(
                        f'<text x="{x}" y="{baseline}" fill="{PALETTE[tone]}" '
                        f'font-size="{size}" font-weight="{weight}">{escape(value)}</text>'
                    )
            y += height
        return "\n".join([*result, "</g>", "</svg>", ""])


def png(svg, workspace):
    """Optional Linux/WSL rasterizer. Only the already public SVG reaches the process."""
    env = dict(os.environ, XDG_CACHE_HOME=str(workspace / ".cache"))
    scratch = workspace / "scratch"
    scratch.mkdir(exist_ok=True)

    def run(*args, payload=b""):
        result = subprocess.run(args, input=payload, capture_output=True, env=env, check=False)
        check(result.returncode == 0, "local renderer failed")
        return result.stdout

    with TemporaryDirectory(dir=scratch) as temp:
        extra = env.get("SEERTRACE_FONT_DIR")
        if not extra and not run("fc-list", ":lang=zh-cn"):
            extra = "/mnt/c/Windows/Fonts"  # Default WSL mount, process-local fallback.
        if extra:
            config = Path(temp) / "fonts.conf"
            config.write_text(
                "<fontconfig><include>/etc/fonts/fonts.conf</include>"
                f"<dir>{escape(str(Path(extra).resolve()))}</dir></fontconfig>",
                encoding="utf-8",
            )
            env["FONTCONFIG_FILE"] = str(config)
        check(run("fc-list", ":lang=zh-cn"), "missing Chinese font")
        raw = run("gdk-pixbuf-thumbnailer", "-s", "2400", "/dev/stdin", "/dev/stdout", payload=svg)
        check(raw.startswith(b"\x89PNG\r\n\x1a\n"), "invalid PNG")
        return raw
