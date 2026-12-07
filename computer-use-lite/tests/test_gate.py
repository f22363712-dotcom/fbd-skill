"""Tests for the danger gate and secret redaction. Pure functions."""

from __future__ import annotations

import pytest

from cu.gate import check_confirm, is_dangerous, is_secret, normalize


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        # The button from the incident this skill exists because of.
        ("提交简历", True),
        ("提交", True),
        ("立即提交", True),
        ("确认删除", True),
        ("保存并提交", True),
        ("去支付", True),
        ("Send", True),
        ("Delete account", True),
        # Trailing particles.
        ("提交吧", True),
    ],
)
def test_dangerous_button_labels(name: str, expected: bool):
    assert is_dangerous(name, "Button") is expected


@pytest.mark.parametrize(
    ("name", "role"),
    [
        # Prose and status text cannot act, so they are never armed. Measured:
        # this one role gate removes 84 of the 86 false positives a naive
        # wordlist produced on a real VS Code tree.
        ("提交", "Text"),
        ("尚未提交", "Text"),
        ("发布", "Document"),
        # Extension card matching on "发布者" -- a ListItem, not a button.
        ("发布者 thykka", "ListItem"),
        # "确认"/"同意" sit in the middle, so neither end anchors. Rejected by
        # the word rule even though the role gate lets Button through.
        ("请确认您已阅读并同意本协议的全部条款", "Button"),
        # This one *does* start with the verb -- only the length gate rejects
        # it, because a control label is short and a sentence is not.
        ("提交您的申请前请确认所有信息填写完整无误并阅读相关条款", "Button"),
    ],
)
def test_benign_cases_are_not_armed(name: str, role: str):
    assert is_dangerous(name, role) is False


def test_unnamed_button_is_not_armed_but_flagged_elsewhere():
    """A nameless button cannot be authorised by name, so the gate stays shut
    and `ref.annotate` raises `danger_unnameable` instead."""
    assert is_dangerous("", "Button") is False


def test_ascii_word_boundaries():
    assert is_dangerous("Send", "Button") is True
    assert is_dangerous("Sending report", "Button") is False
    assert is_dangerous("Resend", "Button") is False


def test_over_matching_is_accepted_for_submission_labels():
    """`提交时间` on a real button would be flagged. That is deliberate:
    over-matching only costs an extra --confirm, under-matching is unsafe.
    In practice a time label is `Text`, so the role gate handles it."""
    assert is_dangerous("提交时间", "Button") is True
    assert is_dangerous("提交时间", "Text") is False


def test_normalize_folds_width_case_and_space():
    assert normalize("Ｐａｙ") == "pay"
    # Whitespace is collapsed, not deleted -- deleting it would weld
    # "Delete account" into "deleteaccount" and disarm every multi-word label.
    assert normalize("Delete  Account") == "delete account"
    assert normalize("　提交　") == "提交"


@pytest.mark.parametrize(
    "name",
    ["Password", "密码", "验证码", "One-time code", "PIN", "Passcode", "API Secret"],
)
def test_secret_terms_detected(name: str):
    assert is_secret("Edit", name) is True


def test_password_flag_alone_is_enough():
    assert is_secret("Edit", "some innocuous label", is_password=True) is True
    assert is_secret("Edit", "Search", is_password=False) is False


def test_check_confirm_accepts_exact_name_or_ref():
    assert check_confirm(None, "提交简历", "abc123") == "danger_requires_confirm"
    assert check_confirm("提交简历", "提交简历", "abc123") is None
    assert check_confirm("abc123", "提交简历", "abc123") is None


def test_check_confirm_needs_a_real_token():
    """An empty token is not authorisation. Without this, a nameless icon
    button (`element_name == ""`) would be unlocked by `--confirm ""`."""
    assert check_confirm("", "提交简历", "abc123") == "danger_requires_confirm"
    assert check_confirm("", "", "abc123") == "danger_requires_confirm"
    assert check_confirm("abc123", "", "abc123") is None


def test_check_confirm_rejects_mismatch():
    assert check_confirm("提交", "提交简历", "abc123") == "confirm_mismatch"
    assert check_confirm("Submit", "提交简历", "abc123") == "confirm_mismatch"
    # Whitespace differences are a mismatch -- verbatim means verbatim.
    assert check_confirm("提交简历 ", "提交简历", "abc123") == "confirm_mismatch"
