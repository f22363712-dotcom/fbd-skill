"""Slice 3 gate: lossless clipboard backup/restore for Unicode Chinese & multiline text."""

from __future__ import annotations

import pytest

from cu import clipboard


class _MemoryClip:
    def __init__(self, initial=None):
        self.text = initial
        self.opened = False
        self.empty_calls = 0

    def open(self):
        assert not self.opened
        self.opened = True

    def close(self):
        self.opened = False

    def has_unicode(self):
        return self.text is not None

    def get_unicode(self):
        assert self.opened
        return self.text

    def empty(self):
        assert self.opened
        self.text = None
        self.empty_calls += 1

    def set_unicode(self, value):
        assert self.opened
        self.text = value


def _install_fake_clip(monkeypatch, initial):
    mem = _MemoryClip(initial)
    monkeypatch.setattr(clipboard, "_backend_open", mem.open)
    monkeypatch.setattr(clipboard, "_backend_close", mem.close)
    monkeypatch.setattr(clipboard, "_backend_has_unicode", mem.has_unicode)
    monkeypatch.setattr(clipboard, "_backend_get_unicode", mem.get_unicode)
    monkeypatch.setattr(clipboard, "_backend_empty", mem.empty)
    monkeypatch.setattr(clipboard, "_backend_set_unicode", mem.set_unicode)
    return mem


def test_preserved_clipboard_restores_chinese_and_newlines(monkeypatch):
    original = "原始内容：张三\n第二行\t保持原样"
    mem = _install_fake_clip(monkeypatch, original)

    with clipboard.preserved_clipboard():
        clipboard.set_clipboard_text("临时粘贴内容")
        assert mem.text == "临时粘贴内容"

    assert mem.text == original
    assert not mem.opened


def test_preserved_clipboard_restores_even_on_exception(monkeypatch):
    original = "异常也要恢复的剪贴板内容"
    mem = _install_fake_clip(monkeypatch, original)

    with pytest.raises(RuntimeError):
        with clipboard.preserved_clipboard():
            clipboard.set_clipboard_text("中途写入")
            raise RuntimeError("boom")

    assert mem.text == original
    assert not mem.opened


def test_preserved_clipboard_handles_empty_or_non_text_without_crash(monkeypatch):
    mem = _install_fake_clip(monkeypatch, None)

    with clipboard.preserved_clipboard():
        clipboard.set_clipboard_text("临时文本")
        assert mem.text == "临时文本"

    assert mem.text is None
    assert not mem.opened
