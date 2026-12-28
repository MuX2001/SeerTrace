"""Small WSL bridge to the foreground Seer window. No persistent screenshots."""

import subprocess
from pathlib import Path


class Stopped(RuntimeError):
    """Lost the preconditions for the next input."""


class Desktop:
    def __init__(self):
        script = Path(__file__).with_name("desktop.ps1").read_text(encoding="utf-8")
        self.process = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        if self.process.stdout.readline().strip() != b"ready":
            self.close()
            raise Stopped("need one visible NewSeer window and Windows PowerShell")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        self.process.stdin.close()
        self.process.stdout.close()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait()

    def _command(self, cmd):
        self.process.stdin.write((cmd + "\n").encode("ascii"))
        self.process.stdin.flush()
        line = self.process.stdout.readline().decode("ascii").strip()
        if line not in ("active", "inactive", "done"):
            raise Stopped(line or "desktop helper ended")
        return line

    def capture(self, *, passive=False):
        self.active = self._command("capture") == "active"
        data = self.process.stdout.read(1600 * 900 * 3)
        if len(data) != 1600 * 900 * 3:
            raise Stopped("short client capture")
        if not passive and not self.active:
            raise Stopped("Seer lost focus")
        return data

    def input(self, action, y=0):
        if self._command(f"{action} {int(y)}") != "done":
            raise Stopped("input cancelled")
