"""The safety layer: what is dangerous to *do*, and what is dangerous to *show*.

Danger gate
-----------
Naive substring matching on element names is unusable. Measured against a real
VS Code tree (3910 elements), the raw wordlist produced 86 hits of which only
2 were actual buttons -- the other 84 were `Text`, `ListItem`, `DataItem` and
`Group` nodes, including a status banner reading "尚未提交" ("not yet
submitted"), whose meaning is the *opposite* of danger, and 16 VS Code
extension cards matching on "发布者" ("publisher").

So the gate narrows in three stages, and only then matches words:

1. **Role gate** -- only actionable roles are armed at all. This alone removes
   84 of those 86 false positives.
2. **Length gate** -- a control label is short; prose is not.
3. **Anchor gate** -- see `_matches_word`.

Redaction
---------
`read` on a login page would otherwise ship the user's password to the model.
This matters more than the danger gate.
"""

from __future__ import annotations

import re
import unicodedata

# Only these can *do* something. Text/Document/ListItem/Group/Pane cannot.
DANGER_ROLES = frozenset(
    {
        "Button",
        "SplitButton",
        "Hyperlink",
        "MenuItem",
        "CheckBox",
        "RadioButton",
        "TabItem",
    }
)

DANGER_WORDS = (
    "提交",
    "发送",
    "支付",
    "付款",
    "下单",
    "确认",
    "删除",
    "移除",
    "注销",
    "撤回",
    "发布",
    "同意",
    "接受",
    "清空",
    "submit",
    "send",
    "pay",
    "delete",
    "remove",
    "confirm",
    "publish",
    "post",
)

# A control label, not a sentence.
MAX_LABEL_LEN = 24

# CJK trailing particles: "提交吧" is still a submit.
_PARTICLES = "吧哦了呀"

SECRET_TERMS = (
    "password",
    "passcode",
    "secret",
    "one-time code",
    "verification code",
    "密码",
    "验证码",
    "口令",
)
_PIN_RE = re.compile(r"\bpin\b")


def normalize(text: str) -> str:
    """Fold width and case, and collapse whitespace runs to a single space.

    Whitespace is *collapsed*, not deleted. Deleting it welds "Delete account"
    into "deleteaccount", and `(?<![a-z])delete(?![a-z])` then matches nothing
    -- silently disarming the gate on every multi-word English label. NFKC also
    folds the ideographic space (U+3000), so CJK labels behave the same.
    """
    folded = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"\s+", " ", folded).strip()


def _matches_word(norm: str, word: str) -> bool:
    """Whether a normalized label expresses `word` as an action.

    For ASCII, word boundaries. `Send` and `Delete account` match; `Sending
    report` and `Resend` do not. (Known limit: a welded label like
    `SendMessage` is missed. Splitting camelCase is not worth the code for a
    wordlist about destructive user actions.)

    For CJK there are no word boundaries, so we anchor to the ends: `提交`,
    `立即提交`, `提交简历` all match, while `提交记录` and `发布者` -- whichever
    end they hang off -- are caught by the length and role gates instead.

    Note we accept *both* ends. The common rule ("action buttons end with the
    verb") has a counterexample that is literally the button from the incident
    this skill exists because of: `提交简历` *starts* with the verb. Over-
    matching is safe here (it only forces an extra --confirm); under-matching
    is not.
    """
    if word.isascii():
        return re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", norm) is not None
    if norm == word:
        return True
    if norm.startswith(word):
        return True
    tail = norm[:-1] if norm.endswith(tuple(_PARTICLES)) else norm
    return tail.endswith(word)


def is_dangerous(name: str, role: str) -> bool:
    """Whether acting on this element needs explicit confirmation."""
    if role not in DANGER_ROLES:
        return False
    norm = normalize(name)
    if not norm or len(norm) > MAX_LABEL_LEN:
        return False
    return any(_matches_word(norm, normalize(w)) for w in DANGER_WORDS)


def is_secret(node_role: str, name: str, is_password: bool = False) -> bool:
    """Whether this element's content must never be echoed back."""
    if is_password:
        return True
    norm = normalize(name)
    if _PIN_RE.search(norm):
        return True
    return any(normalize(t) in norm for t in SECRET_TERMS)


def check_confirm(confirm: str | None, element_name: str, element_ref: str) -> str | None:
    """Validate an authorisation token. Returns an error reason, or None if fine.

    `--confirm` must be either the element's name reproduced verbatim or its
    ref. Reproducing the name is deliberate friction: it forces the caller to
    state *what* it is about to do, which is what stops a slipped click.

    A nameless element (an icon button) can only be authorised by ref, since
    there is no name to reproduce -- so an empty `confirm` never counts as
    provided, and an empty `element_name` never counts as a match.
    """
    if not confirm:
        return "danger_requires_confirm"
    if confirm == element_ref:
        return None
    if element_name and confirm == element_name:
        return None
    return "confirm_mismatch"


DENIED_PROCESSES = frozenset(
    {
        "1password.exe",
        "bitwarden.exe",
        "keepass.exe",
        "keepassxc.exe",
        "lockapp.exe",
        "credentialuibroker.exe",
        "consent.exe",
        "sechealthui.exe",
    }
)


def is_denied_process(process_name: str) -> bool:
    """Hard deny list for password managers, lock screen, and Windows security prompts."""
    norm = (process_name or "").strip().casefold()
    return bool(norm) and norm in DENIED_PROCESSES


def is_denied_app_name(name: str) -> bool:
    """Whether an app name, exe stem, or path matches a hard-denied sensitive process."""
    raw = (name or "").strip().casefold()
    if not raw:
        return False
    base = raw.replace("\\", "/").rsplit("/", 1)[-1]
    stem = base[:-4] if base.endswith(".exe") else base
    if base in DENIED_PROCESSES:
        return True
    for proc in DENIED_PROCESSES:
        proc_stem = proc[:-4] if proc.endswith(".exe") else proc
        if stem == proc_stem or proc_stem in raw:
            return True
    return False
