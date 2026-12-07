#!/usr/bin/env python
"""Self-contained Windows desktop Eval bench launcher (WinForms UIA bench).

Launches `evals/bench_app.ps1` via PowerShell STA using UTF-16LE `-EncodedCommand`
so Windows PowerShell 5.1 renders Chinese UIA names accurately without encoding issues.
Exposes real Win32/WinForms UIA controls ("CU Eval 靶场") for E0/E1/E2 tests.
"""

from __future__ import annotations

import argparse
import base64
import signal
import subprocess
import sys
from pathlib import Path

PS1_PATH = Path(__file__).resolve().parent / "bench_app.ps1"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CU Eval desktop test bench")
    parser.add_argument("--ready-file", default="", help="Path to create once window is painted")
    args = parser.parse_args(argv)

    script_text = PS1_PATH.read_text(encoding="utf-8-sig")
    # Inline $ReadyFile directly so -EncodedCommand works cleanly across PowerShell versions.
    escaped_ready = args.ready_file.replace("'", "''")
    body = script_text.replace(
        'param(\n    [string]$ReadyFile = ""\n)',
        f"$ReadyFile = '{escaped_ready}'",
    ).lstrip("\ufeff")
    encoded = base64.b64encode(body.encode("utf-16le")).decode("ascii")

    proc = subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-STA",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            encoded,
        ]
    )

    def _quit(*_args) -> None:
        if proc.poll() is None:
            proc.terminate()

    signal.signal(signal.SIGINT, _quit)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _quit)

    try:
        return proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())
