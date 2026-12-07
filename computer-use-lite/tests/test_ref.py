"""Tests for the content-addressed ref scheme.

All pure functions -- no GUI, no browser, no UIA.
"""

from __future__ import annotations

import pytest

from cu.model import RawNode, Target, Truncation, render_read
from cu.ref import annotate, resolve


def _elements(root: RawNode, **kwargs) -> list:
    """`annotate`, discarding the truncation.

    Most tests here are about refs, not about what a walk left out; spelling the
    `[0]` at every call site would bury the thing each test is actually about.
    The truncation tests below call `annotate` directly.
    """
    return annotate(root, **kwargs)[0]


def _tree():
    """A window with two identically-named buttons under different parents."""
    return RawNode(
        role="Window",
        name="App",
        children=[
            RawNode(
                role="Toolbar",
                name="Main",
                children=[
                    RawNode(role="Button", name="提交"),
                    RawNode(role="Button", name="取消"),
                ],
            ),
            RawNode(
                role="Pane",
                name="Dialog",
                children=[
                    RawNode(role="Button", name="提交"),
                ],
            ),
        ],
    )


def _chain(pairs: list[tuple[str, str]]) -> RawNode:
    """A single descending chain, outermost first."""
    node = RawNode(role=pairs[-1][0], name=pairs[-1][1])
    for role, name in reversed(pairs[:-1]):
        node = RawNode(role=role, name=name, children=[node])
    return node


def test_same_name_different_parent_gets_different_ref():
    elements = _elements(_tree())
    submits = [e for e in elements if e.name == "提交"]
    assert len(submits) == 2
    assert submits[0].ref != submits[1].ref


def test_identical_siblings_get_distinct_refs_via_ordinal():
    root = RawNode(
        role="Window",
        name="W",
        children=[RawNode(role="Button", name="删除") for _ in range(3)],
    )
    elements = _elements(root)
    refs = [e.ref for e in elements if e.name == "删除"]
    assert len(refs) == 3
    assert len(set(refs)) == 3


def test_anonymous_container_children_do_not_collide():
    """Regression for the measured 39%-collision bug.

    Two identical anonymous `Pane` siblings each holding one anonymous child
    previously produced the *same* parent chain and the same ordinal, so both
    children got one ref. Carrying each ancestor's ordinal into the chain
    fixes it; this test fails if that line is ever removed.
    """
    root = RawNode(
        role="Window",
        name="W",
        children=[
            RawNode(role="Pane", children=[RawNode(role="Pane")]),
            RawNode(role="Pane", children=[RawNode(role="Pane")]),
        ],
    )
    elements = _elements(root)
    refs = [e.ref for e in elements]
    assert len(refs) == len(set(refs)), "anonymous siblings collided"


def test_deeply_nested_anonymous_chain_stays_unique():
    """The same bug at depth, where Chromium/Electron trees actually live."""

    def chain() -> RawNode:
        node = RawNode(role="Pane")
        for _ in range(4):
            node = RawNode(role="Pane", children=[node])
        return node

    root = RawNode(role="Window", name="W", children=[chain(), chain(), chain()])
    refs = [e.ref for e in _elements(root, max_depth=10)]
    assert len(refs) == len(set(refs))


def test_ref_is_stable_across_identical_walks():
    """Rebuilding the tree without changing content must reproduce every ref."""
    first = {e.ref for e in _elements(_tree())}
    second = {e.ref for e in _elements(_tree())}
    assert first == second


def test_ref_changes_when_content_changes():
    """A renamed element must not keep its ref -- that is what makes
    `ref_not_found` a safety property rather than an inconvenience."""
    before = {e.name: e.ref for e in _elements(_tree())}
    changed = _tree()
    changed.children[1].children[0].name = "立即提交"
    after = {e.name: e.ref for e in _elements(changed)}
    assert before["提交"] != after["立即提交"]


def test_named_element_is_anchored():
    elements = _elements(_tree())
    button = next(e for e in elements if e.name == "取消")
    assert button.confidence == "anchored"


def test_nameless_element_is_positional():
    root = RawNode(role="Window", name="W", children=[RawNode(role="Pane")])
    pane = _elements(root)[1]
    assert pane.confidence == "positional"


def test_named_element_under_anonymous_ancestor_is_still_anchored():
    """Anchoring is about the element's own identity, not its ancestry.

    An earlier version required every ancestor to be named too. Measured on a
    real page that marked 56 of 57 elements positional -- Chromium wraps
    everything in unnamed `generic` containers -- which made the marker noise.
    The unnamed ancestors still contribute ordinals to the hash, so a structural
    shift still changes the ref and the lookup still refuses.
    """
    root = RawNode(
        role="Window",
        name="W",
        children=[RawNode(role="Pane", children=[RawNode(role="Button", name="OK")])],
    )
    button = next(e for e in _elements(root) if e.name == "OK")
    assert button.confidence == "anchored"


def test_structural_shift_changes_the_ref_even_when_anchored():
    """The safety property does not depend on the confidence tier: inserting an
    anonymous sibling above the target changes the target's ref."""

    def tree(*, extra: bool) -> RawNode:
        children = [RawNode(role="Pane")] if extra else []
        children.append(RawNode(role="Pane", children=[RawNode(role="Button", name="OK")]))
        return RawNode(role="Window", name="W", children=children)

    before = next(e for e in _elements(tree(extra=False)) if e.name == "OK")
    after = next(e for e in _elements(tree(extra=True)) if e.name == "OK")
    assert before.confidence == "anchored"
    assert before.ref != after.ref


def test_danger_flag_only_for_dangerous_roles():
    root = RawNode(
        role="Window",
        name="W",
        children=[
            RawNode(role="Button", name="提交"),
            RawNode(role="Text", name="提交"),
        ],
    )
    from cu.gate import DANGER_ROLES, is_dangerous

    elements = _elements(
        root,
        danger_roles=DANGER_ROLES,
        is_dangerous=lambda n: is_dangerous(n.name, n.role),
    )
    by_role = {e.role: e for e in elements}
    assert by_role["Button"].danger is True


def test_redaction_blanks_name_and_value():
    root = RawNode(
        role="Window",
        name="W",
        children=[RawNode(role="Edit", name="Password", value="hunter2", is_password=True)],
    )
    edit = next(e for e in _elements(root, is_redacted=lambda n: n.is_password) if e.role == "Edit")
    assert edit.redacted is True
    assert edit.name == ""
    assert edit.value is None
    assert edit.display_name == "[redacted]"


def test_resolve_refuses_on_zero_and_many():
    root = RawNode(
        role="Window",
        name="W",
        children=[RawNode(role="Button", name="删除") for _ in range(2)],
    )
    elements = _elements(root)
    dup_ref = elements[1].ref

    missing = "0" * 12
    match, hits = resolve(elements, missing)
    assert match is None
    assert hits == []

    # Two elements sharing a ref is the ambiguity case; resolve must not pick.
    shadowed = elements[1].ref
    match, hits = resolve([elements[1], elements[1]], shadowed)
    assert match is None
    assert len(hits) == 2

    match, hits = resolve(elements, dup_ref)
    assert match is not None
    assert len(hits) == 1


@pytest.mark.parametrize("depth_cap", [1, 2, 3])
def test_depth_cap_limits_walk(depth_cap: int):
    elements = _elements(_tree(), max_depth=depth_cap)
    assert all(e.depth <= depth_cap for e in elements)


def test_node_cap_limits_walk():
    root = RawNode(
        role="Window",
        name="W",
        children=[RawNode(role="Button", name=f"b{i}") for i in range(50)],
    )
    assert len(_elements(root, max_nodes=10)) == 10


# -- truncation reporting ----------------------------------------------------
#
# This block exists because of a real failure: at the old default depth the tool
# returned 33 rows of empty wrappers from a page holding 16,710 characters, and
# the output gave no sign anything had been cut. A cut tree and a small page
# render identically, so the cut has to be announced.


def test_an_uncut_walk_reports_nothing():
    elements, truncation = annotate(_tree())
    assert truncation is None, "a complete walk must not claim it was cut"
    assert len(elements) == 6


def test_a_depth_cut_is_reported_and_names_the_limit():
    root = _chain([("Window", "W"), ("Pane", ""), ("Pane", ""), ("Button", "OK")])
    elements, truncation = annotate(root, max_depth=2)

    assert [e.depth for e in elements] == [0, 1, 2], "the Button is out of range"
    assert truncation is not None
    assert truncation.depth is True
    assert truncation.nodes is False
    assert truncation.max_depth == 2
    assert "depth > 2" in truncation.describe()


def test_a_real_leaf_at_the_depth_limit_is_not_a_cut():
    """The subtle half of the depth rule.

    Stopping *at* the limit is only a truncation if there was something below to
    reach. A genuine leaf sitting exactly on the boundary must not be reported,
    or every shallow page would carry a false alarm and the marker would stop
    being read.
    """
    root = RawNode(role="Window", name="W", children=[RawNode(role="Button", name="OK")])
    elements, truncation = annotate(root, max_depth=1)
    assert [e.name for e in elements] == ["W", "OK"]
    assert truncation is None


def test_a_node_cut_is_reported_and_names_the_limit():
    root = RawNode(
        role="Window",
        name="W",
        children=[RawNode(role="Button", name=f"b{i}") for i in range(50)],
    )
    elements, truncation = annotate(root, max_nodes=10)
    assert len(elements) == 10
    assert truncation is not None
    assert truncation.nodes is True
    assert truncation.depth is False
    assert "more than 10 elements" in truncation.describe()


def test_exactly_max_nodes_with_nothing_after_it_is_not_a_cut():
    """The boundary the old CLI heuristic got wrong.

    `cu read` used to infer truncation from `len(elements) >= args.max`, which
    reported a cut on any page whose element count happened to land exactly on
    the cap. Counting what was skipped is the only honest test.
    """
    root = RawNode(
        role="Window",
        name="W",
        children=[RawNode(role="Button", name=f"b{i}") for i in range(9)],
    )
    elements, truncation = annotate(root, max_nodes=10)
    assert len(elements) == 10
    assert truncation is None


def test_both_limits_at_once_are_both_reported():
    """A cut can have two causes at once, and both belong in the message.

    `_tree()` has two children under the root, which is what makes this
    reachable: a single descending chain runs out of depth and *ends*, so the
    node cap never gets a chance to fire. Two siblings mean the walk continues
    past the depth cut and then finds no budget left.
    """
    _, truncation = annotate(_tree(), max_depth=1, max_nodes=2)
    assert truncation is not None
    assert truncation.depth is True
    assert truncation.nodes is True
    assert "depth > 1 and more than 2 elements" == truncation.describe()


def test_merge_combines_a_walker_cut_with_an_annotator_cut():
    """The native backend cuts in two places: its walker spends a node budget
    before the tree exists, and `annotate` trims what the walker produced. Either
    can be the one that ran out, and the caller has to hear about both."""
    walker = Truncation(nodes=True, max_nodes=400)
    deep = Truncation(depth=True, max_depth=6, max_nodes=400)
    merged = deep.merge(walker)
    assert merged.depth is True
    assert merged.nodes is True
    assert deep.merge(None) == deep, "merging nothing must be a no-op"


def test_truncation_is_falsy_when_empty():
    assert not Truncation()
    assert Truncation(depth=True)


def test_render_read_announces_a_cut_and_stays_quiet_otherwise():
    target = Target(backend="web", ident="1", label="X")
    elements, truncation = annotate(
        RawNode(role="Window", name="W", children=[RawNode(role="Pane")]),
        max_nodes=1,
    )

    plain = render_read(target, elements)
    assert "truncated" not in plain

    announced = render_read(target, elements, truncation=truncation)
    assert "[truncated: more than 1 elements -- 1 shown]" in announced


def test_target_render_shows_note_and_guard_together():
    """A note is a caveat, a guard is a refusal. Both must be visible."""
    plain = Target(backend="native", ident="1", label="记事本", detail="notepad.exe")
    assert plain.render() == '[native]  "记事本"  notepad.exe'

    noted = Target(
        backend="native",
        ident="2",
        label="x - Code",
        detail="Code.exe",
        note="chromium-embedded",
        guard="window_minimized",
    )
    rendered = noted.render()
    assert "<chromium-embedded>" in rendered
    assert "[window_minimized]" in rendered
