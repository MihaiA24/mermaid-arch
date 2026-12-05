from __future__ import annotations

import pytest

from mermaid_arch.mermaid import render_mermaid

_PAINT = """elements => elements.map(element => {
    const {fill, stroke} = getComputedStyle(element);
    return [fill, stroke];
})"""


@pytest.mark.browser
def test_hand_drawn_flowchart_colours_hatch_and_outline_separately(browser_session) -> None:
    source = """flowchart LR
    plain[Neutral] --> service[Service] --> queued{Pending}
    store@{shape: datastore}
    class service,queued,store app
    class queued new
    """
    svg = render_mermaid(
        browser_session, source, preset="archify", config={"look": "handDrawn"}
    ).svg
    with browser_session.page({"/": f"<!doctype html>{svg}"}) as page:
        shapes = ".rough-node[id*='-flowchart-{}-'] > g:not(.label) > path"
        assert page.locator(shapes.format("plain")).evaluate_all(_PAINT) == [
            ["none", "rgb(255, 255, 255)"],
            ["none", "rgb(100, 116, 139)"],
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
        assert queued.evaluate_all(
            "elements => elements.map(element => getComputedStyle(element).strokeDasharray)"
        ) == ["none", "6px, 4px"]
        assert page.locator(shapes.format("store")).evaluate_all(_PAINT) == [
            ["none", "rgb(239, 246, 255)"],
            ["none", "rgb(37, 99, 235)"],
            ["none", "rgb(37, 99, 235)"],
        ]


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
    svg = render_mermaid(browser_session, source, preset="archify").svg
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
                assert page.locator(f".rough-node > .row-rect-{row} > path").evaluate_all(
                    _PAINT
                ) == [["none", color], ["none", "rgb(238, 222, 187)"]]
        tag, paint = ("p", "color") if html_labels else ("text", "fill")
        label_colours = page.locator(f".attribute-name {tag}").evaluate_all(
            f"elements => elements.map(element => getComputedStyle(element).{paint})"
        )
        assert label_colours == ["rgb(203, 213, 225)"] * (4 if look == "handDrawn" else 2)
