"""Shared element and verdict model for both backends.

The verdict vocabulary deliberately mirrors Orca's, including its rendering
(`unverified (no observable change)` -- spaces, not underscores). Orca's own
Windows runtime never actually reaches `verified`; we do, so we own that tier
and the risk of over-claiming it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

RefConfidence = Literal["anchored", "positional"]
VerdictStatus = Literal["verified", "unverified", "error"]

Rect = tuple[float, float, float, float]


@dataclass(frozen=True)
class Truncation:
    """What a walk left out, and which of the two limits did it.

    This exists because a cut-short tree and a genuinely small page render
    identically. Measured on a real X article: at the old default depth the tool
    returned 33 rows of empty wrappers while the page's own text was 16,710
    characters, and nothing in the output said so -- the same "plausible tree
    with none of the content" trap this tool warns about for Chromium-embedded
    apps, produced by the tool itself.

    `depth` and `nodes` are separate because they mean different things to the
    caller: a depth cut says "go deeper", a node cut says "there is more here
    than any single read should carry, narrow it with --filter or a bigger --max".
    """

    depth: bool = False
    nodes: bool = False
    max_depth: int = 0
    max_nodes: int = 0

    def __bool__(self) -> bool:
        return self.depth or self.nodes

    def merge(self, other: Truncation | None) -> Truncation:
        """Combine two cuts. A backend that trims while walking and the annotator
        that trims afterwards can each be the one that ran out; the caller needs
        to hear about either."""
        if other is None:
            return self
        return Truncation(
            depth=self.depth or other.depth,
            nodes=self.nodes or other.nodes,
            max_depth=max(self.max_depth, other.max_depth),
            max_nodes=max(self.max_nodes, other.max_nodes),
        )

    def describe(self) -> str:
        reasons = []
        if self.depth:
            reasons.append(f"depth > {self.max_depth}")
        if self.nodes:
            reasons.append(f"more than {self.max_nodes} elements")
        return " and ".join(reasons) or "nothing"


@dataclass
class RawNode:
    """A backend-neutral node, produced by a backend's tree walk.

    `handle` holds whatever the backend needs to act on this node later. It is
    only meaningful within the walk that produced it -- never persist it.
    """

    role: str
    name: str = ""
    aid: str = ""
    value: str | None = None
    rect: Rect | None = None
    is_password: bool = False
    handle: object | None = None
    children: list[RawNode] = field(default_factory=list)


@dataclass
class Element:
    ref: str
    role: str
    name: str
    value: str | None
    rect: Rect | None
    depth: int
    confidence: RefConfidence
    danger: bool = False
    danger_unnameable: bool = False
    redacted: bool = False
    node: RawNode | None = None

    @property
    def display_name(self) -> str:
        if self.redacted:
            return "[redacted]"
        return self.name


@dataclass
class Verdict:
    """The outcome of an action, separating 'what I did' from 'what I can prove'."""

    status: VerdictStatus
    reason: str | None = None
    observed: dict = field(default_factory=dict)

    def render(self) -> str:
        if not self.reason:
            return self.status
        return f"{self.status} ({self.reason.replace('_', ' ')})"

    @property
    def ok(self) -> bool:
        return self.status != "error"


def error(reason: str, **observed) -> Verdict:
    return Verdict("error", reason, observed)


def unverified(reason: str, **observed) -> Verdict:
    return Verdict("unverified", reason, observed)


def verified(**observed) -> Verdict:
    return Verdict("verified", None, observed)


@dataclass
class Target:
    """Something we can read and act on: a native window, or a browser page."""

    backend: str  # "native" | "web"
    ident: str  # hwnd as decimal, or the CDP page identity
    label: str  # window title / page title
    detail: str = ""  # process name / URL
    note: str = ""  # a caveat to show alongside, not a refusal
    guard: str | None = None  # non-None => refuse to act, with this reason

    def render(self) -> str:
        parts = [f"[{self.backend}]", f'"{self.label}"']
        if self.detail:
            parts.append(self.detail)
        line = "  ".join(parts)
        if self.note:
            line += f"  <{self.note}>"
        if self.guard:
            line += f"  [{self.guard}]"
        return line


def render_read(
    target: Target, elements: list[Element], *, truncation: Truncation | None = None
) -> str:
    """The read format, identical for both backends.

    Line-oriented on purpose: it is meant to be pasted straight into a model,
    or diffed by a human. `[DANGER]` is computed here, at read time, so a
    dangerous control is visible before anyone tries to act on it -- rather
    than surfacing only as a refusal later.
    """
    lines = [f"[target] {target.render()}"]
    for el in elements:
        marks = []
        if el.danger:
            marks.append("DANGER")
        if el.danger_unnameable:
            marks.append("DANGER-UNNAMEABLE")
        if el.confidence == "positional":
            marks.append("positional")
        line = f'{"  " * el.depth}{el.role:<10} "{el.display_name}"'
        if el.value is not None:
            shown = "[redacted]" if el.redacted else el.value
            line += f"  value={shown!r}"
        line += f"  ref={el.ref}"
        if marks:
            line += "  [" + " ".join(marks) + "]"
        lines.append(line)
    if truncation:
        # Name the limit, not just the fact: the caller's next move differs
        # depending on which one ran out. A silent cut is the failure mode this
        # whole tool exists to avoid.
        lines.append(f"[truncated: {truncation.describe()} -- {len(elements)} shown]")
    return "\n".join(lines)


def fingerprint(elements: list[Element]) -> dict[str, tuple[str, str, str | None]]:
    """A comparable snapshot of a walk, keyed by ref."""
    return {el.ref: (el.role, el.display_name, el.value) for el in elements}


def verify(
    do: str,
    ref: str,
    value: str | None,
    before: dict[str, tuple[str, str, str | None]],
    after_elements: list[Element],
    *,
    redacted: bool = False,
    clipboard_paste: bool = False,
) -> Verdict:
    """Decide what an action's outcome is *provable* as.

    Shared by both backends on purpose: two copies of this would drift, and the
    whole point of the verdict vocabulary is that it means one thing.

    The rule is that `verified` requires positive evidence. An action that
    completed without any observable change to the tree is `unverified`, not
    success -- the original incident produced a confident success report from a
    click that did something entirely different.
    """
    after = fingerprint(after_elements)
    matched = [el for el in after_elements if el.ref == ref]

    if do == "fill":
        if not matched:
            return unverified("element_gone_or_changed", ref=ref)
        if redacted or matched[0].redacted:
            # Chromium suppresses password values, and we redact by name; there
            # is nothing to compare against, so do not claim a match.
            return unverified("value_redacted", ref=ref)
        if clipboard_paste and matched[0].value is None:
            changed = sorted(r for r in set(before) | set(after) if before.get(r) != after.get(r))
            if changed:
                return verified(ref=ref, via="clipboard_paste", changed_elements=len(changed))
            return unverified("clipboard_paste_unverified", ref=ref)
        if matched[0].value != (value or ""):
            return error("value_mismatch", expected=value, observed=matched[0].value)
        return verified(ref=ref, value=matched[0].value)

    if do in ("check", "uncheck") and matched and matched[0].value in ("on", "off"):
        expected_state = "on" if do == "check" else "off"
        if matched[0].value != expected_state:
            return error("state_mismatch", expected=expected_state, observed=matched[0].value)
        return verified(ref=ref, value=matched[0].value)

    if not matched:
        return unverified("element_gone_or_changed", ref=ref)

    changed = sorted(r for r in set(before) | set(after) if before.get(r) != after.get(r))
    if not changed:
        return unverified("no_observable_change", ref=ref)
    return verified(ref=ref, changed_elements=len(changed))
