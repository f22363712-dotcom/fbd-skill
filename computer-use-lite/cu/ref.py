"""Content-addressed element references.

A ref is a content *fingerprint*, not an identity. Three rules make it safe:

1. Every ancestor contributes **its own ordinal** to the chain. Without this,
   identical anonymous containers on the same path collapse into one chain
   fragment and their children collide. Measured on a 3910-element VS Code
   tree: 220 colliding refs covering 1538 elements (39%), worst ref matching
   247 distinct elements. With ancestor ordinals: 0 collisions.

2. Ordinal is computed **among same-signature siblings only**. Identical
   siblings are the only ones that need disambiguating.

3. A ref is only `anchored` when the element carries a Name or an AutomationId
   of its own. Otherwise it has degenerated to a positional index --
   structurally the same thing as the array index that caused the original
   incident, merely disguised by a hash -- and is marked `positional` so callers
   can prefer something else. Measured: 16.8% of a VS Code tree is positional.

   The test is on the element *itself*, not its ancestors. An earlier version
   also required every ancestor to be named, which sounded stricter but was
   useless in practice: measured on a real page, that rule marked 56 of 57
   elements positional, because Chromium wraps everything in unnamed `generic`
   containers. A marker that fires on nearly everything stops being read, and
   the marker next to it is `[DANGER]`. Unnamed ancestors still contribute their
   ordinals to the hash, so a structural shift changes the ref and the lookup
   refuses -- which is the safety property; the confidence tier is only a
   warning about how likely a spurious refusal is.
"""

from __future__ import annotations

import hashlib

from .model import Element, RawNode, Truncation

REF_LENGTH = 12
FULL_HASH_LENGTH = 40


def signature(node: RawNode) -> str:
    """What makes this node distinguishable from its siblings."""
    return f"{node.role}|{node.name}|{node.aid}"


def _hash(chain: str) -> str:
    return hashlib.sha1(chain.encode("utf-8")).hexdigest()


def annotate(
    root: RawNode,
    *,
    max_depth: int = 6,
    max_nodes: int = 400,
    danger_roles: frozenset[str] = frozenset(),
    is_dangerous=None,
    is_redacted=None,
) -> tuple[list[Element], Truncation | None]:
    """Walk `root` and produce ref-annotated elements, in document order.

    Depth and node caps are enforced here so a pathological tree (Chromium's
    anonymous Pane soup) can't blow up the caller -- and *what they cut is
    returned*, because a tree that was cut short and a page that is genuinely
    small produce the same output otherwise. Measured on a real X article: 33
    rows of empty wrappers, while the page held 16,710 characters of text. The
    caps can stay; the silence was the defect.
    """
    out: list[Element] = []
    cut_depth = False
    cut_nodes = False

    def visit(
        node: RawNode,
        depth: int,
        parent_chain: str,
        sibling_counts: dict[str, int],
    ) -> None:
        nonlocal cut_depth, cut_nodes
        # Both flags are set only when a node that would otherwise have been
        # emitted is skipped -- so a tree of exactly `max_nodes` elements, with
        # nothing after the last one, reports no cut.
        if len(out) >= max_nodes:
            cut_nodes = True
            return
        if depth > max_depth:
            cut_depth = True
            return

        sig = signature(node)
        ordinal = sibling_counts.get(sig, 0)
        sibling_counts[sig] = ordinal + 1

        # Rule 1: the ancestor's ordinal is part of the chain it passes down.
        chain = f"{parent_chain}>{sig}#{ordinal}"

        digest = _hash(chain)
        anchored = bool(node.name or node.aid)

        danger = bool(is_dangerous and node.role in danger_roles and is_dangerous(node))
        redacted = bool(is_redacted and is_redacted(node))

        out.append(
            Element(
                ref=digest[:REF_LENGTH],
                role=node.role,
                name="" if redacted else node.name,
                value=None if redacted else node.value,
                rect=node.rect,
                depth=depth,
                confidence="anchored" if anchored else "positional",
                danger=danger,
                # A nameless button can never be authorised by --confirm "<name>",
                # so flag it rather than letting the gate silently not apply.
                danger_unnameable=node.role in danger_roles and not node.name.strip(),
                redacted=redacted,
                node=node,
            )
        )

        if depth == max_depth:
            # Children exist but are out of range. A leaf here is not a cut.
            cut_depth = cut_depth or bool(node.children)
            return
        child_counts: dict[str, int] = {}
        for child in node.children:
            visit(child, depth + 1, chain, child_counts)

    visit(root, 0, "", {})

    truncation = Truncation(
        depth=cut_depth, nodes=cut_nodes, max_depth=max_depth, max_nodes=max_nodes
    )
    return out, (truncation if truncation else None)


def resolve(elements: list[Element], ref: str) -> tuple[Element | None, list[Element]]:
    """Resolve a ref against a *freshly walked* element list.

    Returns (match, all_matches). The caller must refuse on 0 or >1. A ref is
    never trusted across invocation boundaries -- resolving against a stale
    walk is exactly the failure this design exists to prevent.
    """
    matches = [el for el in elements if el.ref == ref]
    if len(matches) == 1:
        return matches[0], matches
    return None, matches
