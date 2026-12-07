"""Tests for `auto` routing and the not-found refusal, with no GUI involved.

The rule under test is the one that produced a real misroute: an X article at
`x.com/0xCodila/article/<id>` is neither a browser window nor URL-shaped, so
`auto` sent it to the native backend, which answered `target_not_found` with an
empty candidate list while the page sat open in the other backend.
"""

from __future__ import annotations

import argparse

import pytest

from cu import backends
from cu.__main__ import _widen
from cu.model import Target, error


def _page(url: str, title: str) -> Target:
    return Target(backend="web", ident=url, label=title, detail=url)


def _args(target: str, backend: str = "auto") -> argparse.Namespace:
    return argparse.Namespace(target=target, backend=backend)


@pytest.fixture
def browser(monkeypatch):
    """A browser that is already running, showing two pages."""

    def install(*, running: bool = True, pages: list[Target] | None = None, fails: bool = False):
        monkeypatch.setattr(backends.web, "running", lambda: running)
        monkeypatch.setattr(
            backends.web,
            "list_targets",
            lambda: ([], "browser_error") if fails else (pages or [], None),
        )

    return install


@pytest.fixture
def no_native(monkeypatch):
    """No native window matches, which is the interesting case for routing."""
    monkeypatch.setattr(backends.native, "find", lambda target: (None, [], "target_not_found"))


def test_a_page_title_routes_to_web_even_though_it_is_not_url_shaped(no_native, browser):
    browser(pages=[_page("https://x.test/0xCodila/article/1", "X")])
    module = backends.choose("auto", "0xCodila/article")
    assert module is backends.web


def test_a_typo_must_not_launch_a_browser(no_native, monkeypatch):
    """`auto`'s conservative rule, and the reason `running()` exists.

    Consulting the web backend costs a browser launch when none is up, so a
    mistyped window title would open a window. `list_targets` must never be
    reached in that state.
    """
    monkeypatch.setattr(backends.web, "running", lambda: False)

    def explode():
        raise AssertionError("list_targets was called with no browser running")

    monkeypatch.setattr(backends.web, "list_targets", explode)
    assert backends.choose("auto", "记事本") is backends.native


def test_an_unrelated_target_still_routes_to_native(no_native, browser):
    browser(pages=[_page("https://x.test/a", "Something Else")])
    assert backends.choose("auto", "记事本") is backends.native


def test_a_broken_browser_does_not_hijack_routing(no_native, browser):
    """A CDP failure must fall back to native, not propagate."""
    browser(fails=True)
    assert backends.choose("auto", "记事本") is backends.native


def test_an_explicit_backend_is_not_second_guessed(browser):
    browser(pages=[_page("https://x.test/a", "X")])
    assert backends.choose("native", "0xCodila/article") is backends.native


def test_a_native_browser_window_routes_to_web(monkeypatch):
    window = Target(backend="native", ident="1", label="X", detail="msedge.exe")
    monkeypatch.setattr(backends.native, "find", lambda target: (window, [window], ""))
    assert backends.choose("auto", "X") is backends.web


# -- the widened refusal -----------------------------------------------------


def test_a_miss_on_native_shows_what_the_browser_has(browser):
    browser(pages=[_page("https://x.test/live", "Live Page")])
    widened = _widen(error("target_not_found", target="gone"), _args("gone"), miss="native")
    assert widened.status == "error"
    assert widened.observed["elsewhere_in"] == "web"
    assert widened.observed["elsewhere"] == ["https://x.test/live"]


def test_a_miss_on_web_shows_the_native_windows(monkeypatch):
    window = Target(backend="native", ident="1", label="记事本", detail="notepad.exe")
    monkeypatch.setattr(backends.native, "list_targets", lambda: [window])
    widened = _widen(error("target_not_found", target="gone"), _args("gone"), miss="web")
    assert widened.observed["elsewhere_in"] == "native"
    assert widened.observed["elsewhere"] == ["记事本"]


def test_widening_never_starts_a_browser(browser, monkeypatch):
    browser(running=False)
    monkeypatch.setattr(
        backends.web,
        "list_targets",
        lambda: pytest.fail("started a browser for an error"),
    )
    unchanged = _widen(error("target_not_found", target="gone"), _args("gone"), miss="native")
    assert "elsewhere" not in unchanged.observed


def test_an_explicit_backend_refusal_is_left_alone(browser):
    browser(pages=[_page("https://x.test/live", "Live Page")])
    original = error("target_not_found", target="gone")
    assert _widen(original, _args("gone", backend="native"), miss="native") is original


def test_other_error_kinds_are_left_alone(browser):
    """Only a not-found is a routing question. A minimized window is not."""
    browser(pages=[_page("https://x.test/live", "Live Page")])
    original = error("window_minimized", target="记事本")
    assert _widen(original, _args("记事本"), miss="native") is original
