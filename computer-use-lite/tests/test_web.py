"""Tests for the web backend's decision logic.

No browser is launched. Importing the module pulls in Playwright, but nothing
here starts one -- these are the checks that run without a desktop session.
"""

from __future__ import annotations

import pytest

from cu.backends.web import _check_url, _find_page, _role
from cu.gate import is_dangerous


class _FakePage:
    """Just enough of a Playwright page for `_find_page` to reason about."""

    def __init__(self, url: str, title: str = ""):
        self.url = url
        self._title = title

    def title(self) -> str:
        return self._title


class _FakeContext:
    def __init__(self, pages: list[_FakePage]):
        self.pages = pages


@pytest.mark.parametrize(
    "url",
    [
        "http://example.test/a",
        "https://example.test/a?b=c#d",
        "file:///C:/tmp/page.html",
        "HTTPS://EXAMPLE.TEST/A",
    ],
)
def test_content_schemes_are_accepted(url: str):
    assert _check_url(url) is None


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "JavaScript:alert(1)",
        "  javascript:alert(1)  ",
        "data:text/html,<b>x</b>",
        "blob:https://example.test/1",
        "about:blank",
        "edge://newtab/",
        "ftp://example.test/f",
        "//example.test/a",
        "example.test",
    ],
)
def test_everything_else_is_refused(url: str):
    """Allowlist, not blocklist: an unknown scheme is refused by default.

    `javascript:` is the one that matters -- navigating to it runs code rather
    than visiting a page -- and case/whitespace must not be a bypass.
    """
    assert _check_url(url) == "url_scheme_refused"


@pytest.mark.parametrize("url", ["", "   ", "\t\n"])
def test_blank_uris_are_refused_as_empty(url: str):
    assert _check_url(url) == "url_empty"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("button", "Button"),
        ("link", "Hyperlink"),
        ("checkbox", "CheckBox"),
        ("radio", "RadioButton"),
        ("combobox", "ComboBox"),
        ("textbox", "Edit"),
        ("menuitem", "MenuItem"),
    ],
)
def test_dom_tag_names_reach_the_shared_vocabulary(raw: str, expected: str):
    """Regression for a real defect: the focus guard never armed on a <button>.

    `_FOCUSED_JS` reports DOM tag names in lower case, while DANGER_ROLES is
    capitalised -- so `is_dangerous` returned False for every focused button,
    including the submit button the guard exists to catch. These cases are the
    exact strings the injected script emits.
    """
    assert _role(raw) == expected


def test_a_focused_control_is_actually_armed():
    """The end that matters: a focused submit control must trip the gate."""
    assert is_dangerous("提交", _role("button")) is True
    assert is_dangerous("删除", _role("link")) is True
    assert is_dangerous("Send", _role("button")) is True
    # ...and a text field must not, or every Enter would be refused.
    assert is_dangerous("提交", _role("textbox")) is False
    # An unmapped tag falls through as a capitalised name; it must not land on
    # a danger role by accident.
    assert is_dangerous("提交", _role("div")) is False


def test_two_tabs_of_one_page_are_refused_rather_than_guessed():
    ctx = _FakeContext(
        [
            _FakePage("https://x.test/a", "Article"),
            _FakePage("https://x.test/a", "Article"),
        ]
    )
    page, reason, candidates = _find_page(ctx, "Article")
    assert page is None
    assert reason == "target_ambiguous"
    assert len(candidates) == 2


def test_a_redirected_page_is_named_in_the_not_found_error():
    """Regression for a real defect: `open` said `verified`, then the target did
    not exist.

    X moved `/i/article/<id>` to `/<handle>/article/<id>` by script seconds
    after load, so the URL `navigate` had read back and reported ceased to
    resolve. No wait in `navigate` can catch that. Reporting where the pages
    actually are is the part the tool *can* do, and it is what was missing when
    this happened -- the refusal arrived with an empty candidate list.
    """
    stale = "https://x.com/i/article/2077744776565149697"
    live = "https://x.com/0xCodila/article/2100984487802708306"
    ctx = _FakeContext([_FakePage(live, "Jev Engineering")])

    page, reason, candidates = _find_page(ctx, stale)
    assert page is None
    assert reason == "target_not_found"
    assert candidates == [live], "the error must show where the page went"


def test_a_not_found_lookup_lists_nothing_when_there_are_no_pages():
    page, reason, candidates = _find_page(_FakeContext([]), "anything")
    assert page is None
    assert reason == "target_not_found"
    assert candidates == []


def test_the_start_page_exists_and_names_itself():
    """The launch page's title is a contract, not decoration.

    Edge gives a fresh profile the same default name as the user's real one, so
    the start page is the only thing that distinguishes the automation window --
    and a missing file degrades silently to a plain new-tab page. Nothing else
    fails loudly if it is renamed or its title edited, so this check is the only
    thing standing between that edit and an unidentifiable window.
    """
    import re

    from cu.backends.web import START_PAGE, _start_url

    assert START_PAGE.is_file(), f"the launch page is missing: {START_PAGE}"
    title = re.search(r"<title>(.*?)</title>", START_PAGE.read_text(encoding="utf-8"), re.S)
    assert title and "自动化浏览器" in title.group(1), "the window would not be identifiable"
    assert _start_url() == START_PAGE.as_uri()
