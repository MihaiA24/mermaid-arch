from __future__ import annotations

import pytest

from mermaid_arch.mermaid import render_mermaid

_PAINT = """elements => elements.map(element => {
    const {fill, stroke} = getComputedStyle(element);
    return [fill, stroke];
})"""
_NEUTRAL = [["none", "rgb(255, 255, 255)"], ["none", "rgb(100, 116, 139)"]]
_APP = [["none", "rgb(239, 246, 255)"], ["none", "rgb(37, 99, 235)"]]
_MUTED = "rgb(203, 213, 225)"


@pytest.mark.browser
def test_hand_drawn_flowchart_colours_hatch_and_outline_separately(browser_session) -> None:
    source = """flowchart LR
    plain[Neutral] --> service[Service] --> queued{Pending}
    rounded(Rounded)
    store@{shape: datastore}
    storeAlias@{shape: data-store}
    junction@{shape: junction}
    class service,queued,store,storeAlias app
    class queued new
    style rounded fill:none,stroke:#f60,stroke-width:1.5px
    """
    svg = render_mermaid(
        browser_session,
        source,
        preset="archify",
        config={
            "look": "handDrawn",
            "htmlLabels": False,
            "themeVariables": {"nodeTextColor": "#a1246e"},
        },
    ).svg
    with browser_session.page({"/": f"<!doctype html>{svg}"}) as page:
        shapes = ".rough-node[id*='-flowchart-{}-'] > g:not(.label) > path"
        assert page.locator(shapes.format("plain")).evaluate_all(_PAINT) == [
            ["none", "rgb(255, 255, 255)"],
            ["none", "rgb(100, 116, 139)"],
        ]
        label = page.locator("[id*='-flowchart-plain-'] .label .text-inner-tspan")
        assert label.evaluate("element => getComputedStyle(element).fill") == "rgb(161, 36, 110)"
        assert page.locator(shapes.format("rounded")).evaluate_all(_PAINT) == [
            ["none", "rgb(255, 102, 0)"]
        ]
        assert page.locator(shapes.format("service")).evaluate_all(_PAINT) == [
            ["none", "rgb(239, 246, 255)"],
            ["none", "rgb(37, 99, 235)"],
        ]
        queued = page.locator(shapes.format("queued"))
        assert queued.evaluate_all(_PAINT) == [
            ["none", "rgb(255, 251, 235)"],
            ["none", "rgb(180, 83, 9)"],
        ]
        dashes = queued.evaluate_all(
            "elements => elements.map(element => getComputedStyle(element).strokeDasharray)"
        )
        assert dashes == ["none", "6px, 4px"]
        for store in ("store", "storeAlias"):
            assert page.locator(shapes.format(store)).evaluate_all(_PAINT) == [
                ["none", "rgb(239, 246, 255)"],
                ["none", "rgb(37, 99, 235)"],
                ["none", "rgb(37, 99, 235)"],
            ]
        assert page.locator(shapes.format("junction")).evaluate_all(_PAINT) == [
            ["rgb(238, 222, 187)", "none"],
            ["rgb(238, 222, 187)", "rgb(238, 222, 187)"],
        ]


@pytest.mark.browser
@pytest.mark.parametrize("html_labels", [False, True])
def test_dark_hand_drawn_labels_and_authored_paint(browser_session, html_labels: bool) -> None:
    source = """flowchart LR
    only-fill[Fill] --> onlyStroke{Stroke} --> onlyHatch{Hatch}
    class only-fill,onlyStroke,onlyHatch new
    style only-fill fill:#d3d9d3
    classDef customStroke stroke:#f60,stroke-dasharray:3 2
    classDef customHatch fill:#123,stroke:none
    class onlyStroke customStroke
    class onlyHatch customHatch
    """
    svg = render_mermaid(
        browser_session,
        source,
        preset="archify",
        config={"look": "handDrawn", "htmlLabels": html_labels},
    ).svg
    with browser_session.page({"/": f"<!doctype html>{svg}"}, color_scheme="dark") as page:
        for node, strokes, dashes in [
            ("only-fill", ["rgb(211, 217, 211)", "rgb(252, 211, 77)"], ["none", "6px, 4px"]),
            ("onlyStroke", ["rgb(60, 45, 27)", "rgb(255, 102, 0)"], ["none", "3px, 2px"]),
            ("onlyHatch", ["rgb(17, 34, 51)"], ["none"]),
        ]:
            paths = page.locator(f"[id*='-flowchart-{node}-'] > g:not(.label) > path")
            assert paths.evaluate_all(_PAINT) == [["none", stroke] for stroke in strokes]
            actual_dashes = paths.evaluate_all(
                "elements => elements.map(element => getComputedStyle(element).strokeDasharray)"
            )
            assert actual_dashes == dashes
        tag, paint = ("p", "color") if html_labels else ("tspan.text-inner-tspan", "fill")
        labels = page.locator(f".rough-node .label {tag}")
        label_colours = labels.evaluate_all(
            f"elements => elements.map(element => getComputedStyle(element).{paint})"
        )
        assert label_colours == ["rgb(203, 213, 225)"] * 3


@pytest.mark.browser
def test_dark_state_markers_stay_solid_and_choices_keep_their_paint(browser_session) -> None:
    source = """stateDiagram-v2
    state Branch <<fork>>
    state Merge <<join>>
    state Decide <<choice>>
    [*] --> Branch
    Branch --> Waiting
    Branch --> Active
    Waiting --> Decide
    Decide --> Merge
    Active --> Merge
    Merge --> [*]
    """
    svg = render_mermaid(
        browser_session,
        source,
        preset="archify",
        config={"themeVariables": {"lineColor": "#111111"}},
    ).svg
    with browser_session.page({"/": f"<!doctype html>{svg}"}, color_scheme="dark") as page:
        marker = "rgb(148, 163, 184)"
        assert page.locator("circle.state-start").evaluate_all(_PAINT) == [[marker, marker]]
        for state in ("Branch", "Merge"):
            assert page.locator(f"[id*='-state-{state}-'] > g > path").evaluate_all(_PAINT) == [
                [marker, "none"],
                ["none", marker],
            ]
        assert page.locator("[id*='-state-Decide-'] > g > path").evaluate_all(_PAINT) == [
            ["rgb(255, 244, 221)", "none"],
            ["none", "rgb(238, 222, 187)"],
        ]


@pytest.mark.browser
def test_hand_drawn_states_take_role_or_authored_paint(browser_session) -> None:
    source = """stateDiagram-v2
    Idle --> Busy
    Busy --> Done
    Done --> Bare
    note right of Idle : waiting
    classDef hot fill:#fde,stroke:#c06
    classDef bare fill:#123,stroke:none
    class Busy app
    class Done hot
    class Bare bare
    """
    svg = render_mermaid(
        browser_session, source, preset="archify", config={"look": "handDrawn"}
    ).svg
    shapes = ".rough-node{} > .label-container > path"
    with browser_session.page({"/": f"<!doctype html>{svg}"}) as page:
        for node, paint in [
            (".statediagram-state[id*='-state-Idle-']", _NEUTRAL),
            (".statediagram-state[id*='-state-Busy-']", _APP),
            (
                ".statediagram-state[id*='-state-Done-']",
                [["none", "rgb(255, 221, 238)"], ["none", "rgb(204, 0, 102)"]],
            ),
            # Without an outline the lone hatch keeps the authored fill, not the role border.
            (".statediagram-state[id*='-state-Bare-']", [["none", "rgb(17, 34, 51)"]]),
            (".statediagram-note", _NEUTRAL),
        ]:
            assert page.locator(shapes.format(node)).evaluate_all(_PAINT) == paint
    with browser_session.page({"/": f"<!doctype html>{svg}"}, color_scheme="dark") as page:
        labels = page.locator(".rough-node.statediagram-state .nodeLabel p")
        assert labels.evaluate_all("ps => ps.map(p => getComputedStyle(p).color)") == [_MUTED] * 4


@pytest.mark.browser
def test_hand_drawn_classes_take_role_paint_and_notes_keep_mermaids(browser_session) -> None:
    source = """classDiagram
    Order --> Svc
    cssClass "Svc" app
    note for Order "pending"
    """
    svg = render_mermaid(
        browser_session, source, preset="archify", config={"look": "handDrawn"}
    ).svg
    shapes = ".rough-node{} > .label-container > path"
    with browser_session.page({"/": f"<!doctype html>{svg}"}) as page:
        assert page.locator(shapes.format("[id*='-classId-Order-']")).evaluate_all(_PAINT) == (
            _NEUTRAL
        )
        assert page.locator(shapes.format("[id*='-classId-Svc-']")).evaluate_all(_PAINT) == _APP
        note = page.locator(shapes.format("[id$='-note0']")).evaluate_all(_PAINT)
        assert note == [["none", "rgb(255, 245, 173)"], ["none", "rgb(228, 219, 149)"]]
    with browser_session.page({"/": f"<!doctype html>{svg}"}, color_scheme="dark") as page:
        labels = page.locator(".rough-node.default .nodeLabel p")
        assert labels.evaluate_all("ps => ps.map(p => getComputedStyle(p).color)") == [_MUTED] * 2


@pytest.mark.browser
def test_hand_drawn_er_and_requirement_boxes_take_role_or_authored_paint(browser_session) -> None:
    sources = {
        """erDiagram
    CUSTOMER ||--o{ ORDER : places
    CUSTOMER ||--|{ LINEITEM : has
    CUSTOMER { string name }
    ORDER { int id }
    class ORDER,LINEITEM app
    style LINEITEM fill:#fde,stroke:#c06,color:#f60
    """: ["[id*='-entity-CUSTOMER-']", "[id*='-entity-ORDER-']", "[id*='-entity-LINEITEM-']"],
        """requirementDiagram
    requirement r {
    id: 1
    text: t
    risk: low
    verifymethod: test
    }
    element e {
    type: sim
    }
    element s {
    type: sim
    }
    e - satisfies -> r
    s - satisfies -> r
    class r,s app
    style s fill:#fde,stroke:#c06,color:#f60
    """: ["[id$='-e']", "[id$='-r']", "[id$='-s']"],
    }
    styled = [["none", "rgb(255, 221, 238)"], ["none", "rgb(204, 0, 102)"]]
    for source, (neutral, app, authored) in sources.items():
        svg = render_mermaid(
            browser_session, source, preset="archify", config={"look": "handDrawn"}
        ).svg
        with browser_session.page({"/": f"<!doctype html>{svg}"}) as page:
            for node, paint in [(neutral, _NEUTRAL), (app, _APP), (authored, styled)]:
                paths = page.locator(
                    f".rough-node{node} > :is(.outer-path, .label-container) > path"
                )
                assert paths.evaluate_all(_PAINT) == paint, node
        # Dark mode mutes plain labels but keeps an authored label colour.
        with browser_session.page({"/": f"<!doctype html>{svg}"}, color_scheme="dark") as page:
            colours = "ps => [...new Set(ps.map(p => getComputedStyle(p).color))]"
            plain = page.locator(f".rough-node:not({authored}) .nodeLabel p")
            assert plain.evaluate_all(colours) == [_MUTED]
            styled_label = page.locator(f".rough-node{authored} .nodeLabel p")
            assert styled_label.evaluate_all(colours) == ["rgb(255, 102, 0)"]


@pytest.mark.browser
def test_dark_hand_drawn_labels_keep_an_authored_colour(browser_session) -> None:
    source = """flowchart LR
    styled["<b>Styled</b> body"] --> plain["<b>Plain</b> body"]
    style styled color:#f60
    """
    svg = render_mermaid(
        browser_session, source, preset="archify", config={"look": "handDrawn"}
    ).svg
    with browser_session.page({"/": f"<!doctype html>{svg}"}, color_scheme="dark") as page:
        colours = "elements => elements.map(element => getComputedStyle(element).color)"
        for node, expected in [
            ("styled", ["rgb(255, 102, 0)"] * 2),
            ("plain", [_MUTED, "rgb(241, 245, 249)"]),
        ]:
            labels = page.locator(f"[id*='-flowchart-{node}-'] .nodeLabel :is(p, b)")
            assert labels.evaluate_all(colours) == expected, node


@pytest.mark.browser
@pytest.mark.parametrize(
    ("look", "html_labels"), [("classic", False), ("handDrawn", False), ("handDrawn", True)]
)
def test_dark_er_rows_alternate_and_keep_their_text_readable(
    browser_session, look: str, html_labels: bool
) -> None:
    source = """erDiagram
    PRODUCT {
        string name
        int quantity
    }
    """
    svg = render_mermaid(
        browser_session, source, preset="archify", config={"look": look, "htmlLabels": html_labels}
    ).svg
    with browser_session.page({"/": f"<!doctype html>{svg}"}, color_scheme="dark") as page:
        for row, color in [("odd", "rgb(17, 28, 46)"), ("even", "rgb(30, 41, 59)")]:
            underlay_row = page.locator(f".node > .row-rect-{row}")
            if look == "handDrawn" and row == "even":
                assert underlay_row.is_hidden()
                body = page.locator('.node > .outer-path > path[stroke="none"]')
                assert body.evaluate("element => getComputedStyle(element).fill") == color
            else:
                assert underlay_row.locator("path").evaluate_all(_PAINT) == [
                    [color, "none"],
                    ["none", "none" if look == "handDrawn" else "rgb(238, 222, 187)"],
                ]
            if look == "handDrawn":
                rough = page.locator(f".rough-node > .row-rect-{row} > path").evaluate_all(_PAINT)
                assert rough == [["none", color], ["none", "rgb(238, 222, 187)"]]
        tag, paint = ("p", "color") if html_labels else ("text", "fill")
        label_colours = page.locator(f".attribute-name {tag}").evaluate_all(
            f"elements => elements.map(element => getComputedStyle(element).{paint})"
        )
        assert label_colours == ["rgb(203, 213, 225)"] * (4 if look == "handDrawn" else 2)
