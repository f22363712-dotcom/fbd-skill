"""Does a login in the automation profile survive a restart?

Run:  python tests/e2e_profile_persistence.py

This is separate from `e2e_incident.py` for one reason: it restarts the
browser, which would pull the ground out from under every other check in a
run. It also takes about a minute.

Why it exists: "log in once and it persists" is a promise the whole login story
rests on, and breaking it is *silent*. Swap the profile for a temp dir, add
`--incognito`, drop back to a non-persistent context -- the tool keeps working
perfectly and you simply have to log in every single time, with nothing
anywhere reporting a problem. This is the only thing that fails loudly.

What it does: writes two cookies into the live profile, hard-kills the browser
without a graceful shutdown, confirms the process really went down, brings it
back, and reads the cookies out again.
"""

from __future__ import annotations

import subprocess
import sys
import time

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cu.backends.web import _debug_port_live, _session, ensure_browser  # noqa: E402

FAILURES: list[str] = []

# Two cookies on a domain nobody here visits: the point is only whether the
# *jar* reaches disk, so the values are never sent anywhere.
COOKIES = [
    {
        "name": "cu_probe_persistent",
        "value": "alive",
        "domain": "example.com",
        "path": "/",
        "expires": 4102444800,  # 2100-01-01
    },
    {
        "name": "cu_probe_session",
        "value": "alive",
        "domain": "example.com",
        "path": "/",
        "expires": -1,  # a session cookie: declares no expiry
    },
]

KILL = (
    "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | "
    "Where-Object { $_.CommandLine -like '*computer-use-lite*' } | "
    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
)


def check(label: str, condition: bool, detail: str = "") -> None:
    print(f"  {'PASS' if condition else 'FAIL'}  {label}{'' if condition else f'  <- {detail}'}")
    if not condition:
        FAILURES.append(label)


def read_jar() -> dict[str, str]:
    with _session() as ctx:
        return {c["name"]: c["value"] for c in ctx.cookies() if c["name"].startswith("cu_probe")}


def main() -> int:
    ensure_browser()
    with _session() as ctx:
        ctx.add_cookies(COOKIES)
    check("both cookies are set to begin with", len(read_jar()) == 2, f"{read_jar()}")

    # Chromium flushes its cookie store on a timer, so killing the instant a
    # cookie is written would measure the flush interval rather than whether the
    # profile keeps cookies at all. A real login sits in a running browser for
    # minutes before the machine goes down, so this is the faithful model.
    print("        (waiting for the cookie store to reach disk...)")
    time.sleep(40)

    subprocess.run(["powershell", "-NoProfile", "-Command", KILL], check=False)
    time.sleep(2)

    # Without this the run proves nothing. If the port were still live,
    # ensure_browser() would attach to the SAME process, and "the cookie
    # survived" would just be the in-memory jar talking to itself.
    if not _debug_port_live():
        check("the browser really went down before restarting", True)
    else:
        check("the browser really went down before restarting", False, "port still live")
        print("        nothing below this line means anything")
        print(f"\nFAILED ({len(FAILURES)}): " + "; ".join(FAILURES))
        return 1

    ensure_browser()
    after = read_jar()
    check(
        "a cookie with an expiry survives",
        after.get("cu_probe_persistent") == "alive",
        f"{after}",
    )
    # Edge restores its session, which is the same mechanism that brings back
    # the previous tabs -- so session cookies ride along too. Measured, not
    # assumed: this is the case that would be lost by a plain cold start.
    check(
        "a session cookie survives too",
        after.get("cu_probe_session") == "alive",
        f"{after}",
    )

    print()
    if FAILURES:
        print(f"FAILED ({len(FAILURES)}): " + "; ".join(FAILURES))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
