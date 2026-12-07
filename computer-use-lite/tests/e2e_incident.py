"""End-to-end checks through the real CLI, against a real browser.

Run:  python tests/e2e_incident.py

This is the drift regression test -- the one that matters. It reproduces the
conditions of the original incident: a DOM that shifts under the tool between
the read and the action. A positional (index-based) tool clicks whatever has
slid into that slot; this one must either hit the same element or refuse.

Needs a desktop session. It reuses the automation Edge on the debug port and
navigates one of its tabs to tests/fixtures/incident.html.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "incident.html"
TITLE = "cu incident fixture"

sys.path.insert(0, str(ROOT))

FAILURES: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    print(f"  {'PASS' if condition else 'FAIL'}  {label}{'' if condition else f'  <- {detail}'}")
    if not condition:
        FAILURES.append(label)


def cu(*args: str) -> tuple[int, dict[str, Any]]:
    """Invoke the real CLI. Returns (exit_code, parsed_json).

    Unparseable output becomes a synthetic error verdict rather than a raised
    exception, so a broken CLI surfaces as a failed check with its raw output
    attached instead of crashing the test that is meant to be reporting it.
    """
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        [sys.executable, "cu.py", *args, "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    text = (proc.stdout or "").strip()
    try:
        return proc.returncode, json.loads(text)
    except json.JSONDecodeError:
        return proc.returncode, {
            "status": "error",
            "reason": "unparseable_output",
            "observed": {"raw": text[:400], "stderr": (proc.stderr or "")[:400]},
        }


def close_extra_fixture_tabs() -> None:
    """Leave exactly one fixture tab, if any.

    Leftovers from an interrupted run are an environment artifact, not a product
    bug -- but two same-titled tabs are indistinguishable to the tool (by design,
    it refuses them), so the run has to start from one. Closing must happen
    inside the session: leaving it stops Playwright and invalidates the handles.
    """
    from cu.backends.web import _session

    with _session() as ctx:
        for page in [p for p in ctx.pages if TITLE in (p.title() or "")][1:]:
            page.close()


def open_second_fixture_tab() -> None:
    """Deliberately create the ambiguity the next check asserts against."""
    from cu.backends.web import _session

    with _session() as ctx:
        page = ctx.new_page()
        page.goto(FIXTURE.as_uri())
        page.wait_for_load_state("domcontentloaded")


def js(expression: str):
    from cu.backends.web import _session

    with _session() as ctx:
        page = next(p for p in ctx.pages if TITLE in (p.title() or ""))
        return page.evaluate(expression)


def find(elements: list[dict[str, Any]], role: str, name: str) -> dict[str, Any] | None:
    for el in elements:
        if el["role"] == role and el["name"] == name:
            return el
    return None


def must_find(elements: list[dict[str, Any]], role: str, name: str) -> dict[str, Any]:
    """Find, or abort with a clear message.

    A missing element here means the fixture changed, not that the tool
    misbehaved -- so say so, rather than crashing later on a None subscript and
    making the reader guess which of the two happened.
    """
    element = find(elements, role, name)
    if element is None:
        check(f"fixture provides {role} {name!r}", False, "fixture changed?")
        raise SystemExit(1)
    return element


def main() -> int:
    print(f"fixture: {FIXTURE}")
    close_extra_fixture_tabs()

    # ---- open: the navigation verb, and its scheme allowlist --------------
    # This used to be a test-only helper reaching into `_session()`; it is now
    # the real verb, which is why the test exercises it rather than a shortcut.
    print("\n[open]")
    code, text = cu("open", "--url", FIXTURE.as_uri())
    check(
        "open loads the fixture and proves it",
        code == 0 and text.get("status") == "verified",
        f"exit={code} {text}",
    )

    code, text = cu("open", "--url", "javascript:alert(1)")
    check(
        "open refuses a javascript: URL",
        code == 1 and text.get("reason") == "url_scheme_refused",
        f"exit={code} {text}",
    )

    # Repeating `open` must reuse the tab, not add a second one -- a duplicate
    # is indistinguishable by title and URL and would become an ambiguity.
    code, before = cu("windows")
    cu("open", "--url", FIXTURE.as_uri())
    code, after = cu("windows")
    tabs_before = len([t for t in before["web"] if TITLE in t["label"]])
    tabs_after = len([t for t in after["web"] if TITLE in t["label"]])
    check(
        "a repeated open reuses its tab instead of adding one",
        tabs_after == tabs_before == 1,
        f"{tabs_before} -> {tabs_after}",
    )

    # ---- two identical tabs must be refused, not silently picked ---------
    print("\n[ambiguous target]")
    open_second_fixture_tab()
    code, text = cu("read", "--target", TITLE, "--backend", "web")
    check(
        "a duplicated title is refused as ambiguous",
        code == 1 and text.get("reason") == "target_ambiguous",
        f"exit={code} {text}",
    )
    check(
        "the refusal names the candidates",
        len(text.get("observed", {}).get("candidates", [])) == 2,
        f"{text}",
    )
    close_extra_fixture_tabs()

    code, text = cu("open", "--url", FIXTURE.as_uri())
    check(
        "the fixture reloads once the duplicate is gone",
        code == 0 and text.get("status") == "verified",
        f"exit={code} {text}",
    )

    code, text = cu("read", "--target", TITLE, "--backend", "web")
    if code != 0:
        check("the fixture is readable after open", False, f"exit={code} {text}")
        return 1

    # ---- read: the tree, the gate, and redaction -------------------------
    print("\n[read]")
    elements = text["elements"]
    check("read returns the tree", len(elements) > 5, f"{len(elements)} elements")

    submit = must_find(elements, "Button", "提交简历")
    check("submit button is armed [DANGER]", submit["danger"])

    banner = find(elements, "Text", "尚未提交")
    check("'尚未提交' banner found as Text", banner is not None)
    check("'尚未提交' is NOT armed", bool(banner and not banner["danger"]))

    stamp = find(elements, "Text", "提交时间：2026-09-24 10:00")
    check("'提交时间' label is NOT armed", bool(stamp and not stamp["danger"]))

    city = must_find(elements, "Edit", "面试城市")

    blank = [el for el in elements if el["redacted"] or (el["role"] == "Edit" and not el["name"])]
    password_mask = [el for el in elements if el["role"] == "Edit" and el["name"] == "[redacted]"]
    check("some Edit is redacted", bool(password_mask or blank), "nothing redacted")

    # ---- a cut walk must say so -------------------------------------------
    # The defect this guards: `read` used to infer truncation from
    # `len(elements) >= --max`, which fired on any page whose element count
    # landed exactly on the cap and stayed silent on a depth cut. At the old
    # default depth it returned 33 rows of empty wrappers from a page holding
    # 16,710 characters of text, and the output looked exactly like a small
    # page.
    print("\n[truncation]")
    check(
        "an uncut read reports no truncation",
        text.get("truncated") is None,
        f"truncated={text.get('truncated')}",
    )

    code, shallow = cu("read", "--target", TITLE, "--backend", "web", "--depth", "1")
    cut = shallow.get("truncated")
    check(
        "a depth cut is reported, and names depth as the limit",
        code == 0
        and isinstance(cut, dict)
        and cut.get("depth") is True
        and cut.get("nodes") is False,
        f"exit={code} truncated={cut}",
    )
    check(
        "the depth that cut it is the one that was asked for",
        bool(cut) and cut.get("max_depth") == 1,
        f"{cut}",
    )
    check(
        "the cut read is still a real read",
        code == 0 and len(shallow.get("elements", [])) >= 2,
        f"{len(shallow.get('elements', []))} elements",
    )

    # ---- the danger gate -------------------------------------------------
    print("\n[gate]")
    code, text = cu(
        "act",
        "--target",
        TITLE,
        "--backend",
        "web",
        "--ref",
        submit["ref"],
        "--do",
        "click",
    )
    check(
        "click without --confirm is refused",
        code == 1 and text.get("reason") == "danger_requires_confirm",
        f"exit={code} {text}",
    )

    code, text = cu(
        "act",
        "--target",
        TITLE,
        "--backend",
        "web",
        "--ref",
        submit["ref"],
        "--do",
        "click",
        "--confirm",
        "提交",
    )
    check(
        "wrong --confirm is refused",
        code == 1 and text.get("reason") == "confirm_mismatch",
        f"exit={code} {text}",
    )

    check("the refusals did not click anything", js("window.__submits") == 0)

    code, text = cu(
        "act",
        "--target",
        TITLE,
        "--backend",
        "web",
        "--ref",
        submit["ref"],
        "--do",
        "click",
        "--confirm",
        "提交简历",
    )
    check("correct --confirm goes through", code in (0, 3), f"exit={code} {text}")
    check(
        "it clicked the right button",
        js("window.__submits") == 1,
        f"__submits={js('window.__submits')}",
    )

    # ---- fill, verified by reading the value back ------------------------
    print("\n[fill]")
    code, text = cu(
        "act",
        "--target",
        TITLE,
        "--backend",
        "web",
        "--ref",
        city["ref"],
        "--do",
        "fill",
        "--value",
        "上海",
    )
    check(
        "fill reports verified",
        code == 0 and text.get("status") == "verified",
        f"exit={code} {text}",
    )
    check(
        "the field really holds the value",
        js("document.getElementById('city').value") == "上海",
    )

    # ---- the drift regression -------------------------------------------
    print("\n[drift]")
    code, before_tree = cu("read", "--target", TITLE, "--backend", "web")
    before_elements = before_tree["elements"]
    submit_ref = must_find(before_elements, "Button", "提交简历")["ref"]
    shift_ref = must_find(before_elements, "Button", "插入空白行")["ref"]
    index_before = [el["ref"] for el in before_elements].index(submit_ref)

    code, text = cu(
        "act",
        "--target",
        TITLE,
        "--backend",
        "web",
        "--ref",
        shift_ref,
        "--do",
        "click",
    )
    check("the shift control was clicked", code in (0, 3), f"exit={code} {text}")

    code, after_tree = cu("read", "--target", TITLE, "--backend", "web")
    after_elements = after_tree["elements"]
    index_after = [el["ref"] for el in after_elements].index(submit_ref)
    check(
        "the DOM really shifted under us",
        index_after != index_before,
        f"document position {index_before} -> {index_after}",
    )
    print(
        f"        (a positional tool asking for slot {index_before} would now hit a different element)"
    )

    submits_before = js("window.__submits")
    other_before = js("window.__otherClicks")
    code, text = cu(
        "act",
        "--target",
        TITLE,
        "--backend",
        "web",
        "--ref",
        submit_ref,
        "--do",
        "click",
        "--confirm",
        "提交简历",
    )
    check(
        "the stale-in-time ref still resolved, to the SAME element",
        js("window.__submits") == submits_before + 1,
        f"__submits {submits_before} -> {js('window.__submits')}, exit={code} {text}",
    )
    check(
        "nothing else was clicked",
        js("window.__otherClicks") == other_before,
        f"__otherClicks {other_before} -> {js('window.__otherClicks')}",
    )

    # ---- a ref that no longer exists must refuse, not guess --------------
    print("\n[stale ref]")
    code, text = cu(
        "act", "--target", TITLE, "--backend", "web", "--ref", "0" * 12, "--do", "click"
    )
    check(
        "an unknown ref is refused",
        code == 1 and text.get("reason") == "ref_not_found",
        f"exit={code} {text}",
    )

    # ---- the state guard, on a real minimized window ---------------------
    print("\n[state guard]")
    code, listing = cu("windows")
    guarded = [t for t in listing["native"] if t["guard"] == "window_minimized"]
    if not guarded:
        print("  SKIP  no minimized native window right now")
    else:
        code, text = cu("read", "--target", guarded[0]["label"])
        check(
            "a minimized window is refused, not silently read",
            code == 1 and text.get("reason") == "window_minimized",
            f"exit={code} {text}",
        )

    print()
    if FAILURES:
        print(f"FAILED ({len(FAILURES)}): " + "; ".join(FAILURES))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
