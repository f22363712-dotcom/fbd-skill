"""Lossless Windows clipboard helpers for safe Unicode/Chinese paste fallback."""

from __future__ import annotations

import time
from contextlib import contextmanager

import uiautomation as auto

try:
    import win32clipboard
    import win32con
except ImportError:  # pragma: no cover
    win32clipboard = None
    win32con = None

_OPEN_RETRIES = 8
_RETRY_DELAY_SEC = 0.025


def _backend_open() -> None:
    if win32clipboard is None:
        raise RuntimeError("win32clipboard unavailable")
    last_exc: Exception | None = None
    for _ in range(_OPEN_RETRIES):
        try:
            win32clipboard.OpenClipboard()
            return
        except Exception as exc:
            last_exc = exc
            time.sleep(_RETRY_DELAY_SEC)
    if last_exc is not None:
        raise last_exc


def _backend_close() -> None:
    if win32clipboard is None:
        return
    try:
        win32clipboard.CloseClipboard()
    except Exception:
        pass


def _backend_has_unicode() -> bool:
    if win32clipboard is None or win32con is None:
        return False
    return bool(win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT))


def _backend_get_unicode() -> str | None:
    if win32clipboard is None or win32con is None:
        return None
    data = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
    return str(data) if data is not None else None


def _backend_empty() -> None:
    if win32clipboard is None:
        return
    win32clipboard.EmptyClipboard()


def _backend_set_unicode(text: str) -> None:
    if win32clipboard is None or win32con is None:
        raise RuntimeError("win32clipboard unavailable")
    win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)


def get_clipboard_text() -> str | None:
    """Return current Unicode text on the Windows clipboard, or None."""
    _backend_open()
    try:
        if not _backend_has_unicode():
            return None
        return _backend_get_unicode()
    finally:
        _backend_close()


def set_clipboard_text(text: str) -> None:
    """Write Unicode text to the Windows clipboard."""
    _backend_open()
    try:
        _backend_empty()
        _backend_set_unicode(text)
    finally:
        _backend_close()


def clear_clipboard() -> None:
    """Empty the Windows clipboard."""
    _backend_open()
    try:
        _backend_empty()
    finally:
        _backend_close()


@contextmanager
def preserved_clipboard():
    """Back up Unicode clipboard text on entry and restore it in `finally`."""
    had_text = False
    saved_text: str | None = None
    try:
        saved_text = get_clipboard_text()
        had_text = saved_text is not None
    except Exception:
        had_text = False
        saved_text = None

    try:
        yield
    finally:
        try:
            if had_text and saved_text is not None:
                set_clipboard_text(saved_text)
            else:
                clear_clipboard()
        except Exception:
            pass


def paste_text(text: str, *, replace: bool = True) -> None:
    """Paste `text` into the focused control without losing original clipboard text."""
    with preserved_clipboard():
        set_clipboard_text(text)
        if replace:
            auto.SendKeys("{Ctrl}a")
            time.sleep(0.03)
        auto.SendKeys("{Ctrl}v")
        time.sleep(0.06)
