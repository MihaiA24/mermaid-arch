from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from test_rendering import EVERY_TYPE, _font

from mermaid_arch.browser import BrowserSession
from mermaid_arch.models import DiagramError, RenderOptions, Source
from mermaid_arch.pele import pele_dark, render_pele, renderer_for
from mermaid_arch.pipeline import render_source

SVG = "{http://www.w3.org/2000/svg}"


@pytest.mark.browser
@pytest.mark.parametrize(
    ("directive", "flag", "renderer"),
    [
        ("", "pele", "pele"),
        ("%% renderer: mermaid\n", "pele", "mermaid"),
        ("%% renderer: pele\n", "mermaid", "pele"),
    ],
)
def test_directive_picks_the_renderer_over_the_flag(
    browser_session, tmp_path: Path, directive: str, flag: str, renderer: str
) -> None:
    path = tmp_path / "diagram.mmd"
    path.write_text(directive + "flowchart TB\n a --> b")
    target = tmp_path / "diagram.svg"
    options = RenderOptions(renderer=flag)
    result = render_source(Source(path), {"svg": target}, options, browser_session)
    assert result.ok, result.diagnostics
    assert result.to_json()["renderer"] == renderer
    drawn_by_pele = "pele" in ET.parse(target).getroot().get("class", "").split()
    assert drawn_by_pele == (renderer == "pele")


@pytest.mark.parametrize(
    ("source", "line"),
    [
        ("%% renderer: pele\nflowchart TB\n %% renderer: mermaid\n a", 3),
        ("flowchart TB\n %% renderer: dagre\n a", 2),
    ],
)
def test_bad_renderer_directive_is_rejected_with_its_line(source: str, line: int) -> None:
    with pytest.raises(DiagramError) as caught:
        renderer_for(source, "pele")
    [diagnostic] = caught.value.diagnostics
    assert (diagnostic.code, diagnostic.line) == ("mermaid/renderer", line)


@pytest.mark.browser
def test_theme_flags_are_disclosed_under_pele(browser_session, tmp_path: Path) -> None:
    source = Source(tmp_path / "diagram.mmd", text="flowchart TB\n a --> b")
    options = RenderOptions(theme="forest", dark_theme="dark")
    result = render_source(source, {}, options, browser_session)
    assert [(d.code, d.message.split()[0]) for d in result.diagnostics] == [
        ("options/ignored", "--theme"),
        ("options/ignored", "--dark-theme"),
    ]


@pytest.mark.browser
def test_mermaid_only_settings_are_disclosed_but_not_the_presets(browser_session) -> None:
    source = (
        "---\nconfig:\n  theme: forest\n  look: handDrawn\n---\n"
        '%%{init: {"layout": "elk"}}%%\nflowchart TB\n a --> b'
    )
    result = render_pele(browser_session, source, config={"theme": "dark"}, preset="archify")
    assert [(d.code, d.line, d.message.split()[0]) for d in result.warnings] == [
        ("mermaid/option-ignored", 3, "theme"),
        ("mermaid/option-ignored", 4, "look"),
        ("mermaid/option-ignored", 6, "layout"),
        ("mermaid/option-ignored", None, "theme"),
    ]
    assert all("%% renderer: mermaid" in d.hint for d in result.warnings)


@pytest.mark.browser
@pytest.mark.parametrize(
    "prefix", ["", "---\ntitle: Test\n---\n", '%%{init: {"theme":"dark"}}%%\n', "%% comment\n\n"]
)
def test_parse_error_reports_original_file_line(browser_session, prefix: str) -> None:
    source = prefix + "flowchart TB\n a --> \n b -->> c ]]"
    with pytest.raises(DiagramError) as caught:
        render_pele(browser_session, source)
    [diagnostic] = caught.value.diagnostics
    assert (diagnostic.code, diagnostic.line) == ("mermaid/parse", source.count("\n") + 1)


@pytest.mark.browser
def test_source_pele_cannot_draw_points_at_mermaid(browser_session) -> None:
    with pytest.raises(DiagramError) as caught:
        render_pele(browser_session, "zenuml\n A.b()")
    [diagnostic] = caught.value.diagnostics
    assert diagnostic.code == "mermaid/renderer-unsupported"
    assert "%% renderer: mermaid" in diagnostic.hint


def test_unknown_icon_is_rejected_before_pele_runs(icons) -> None:
    with BrowserSession() as session, pytest.raises(DiagramError) as caught:
        render_pele(session, 'flowchart TB\n a["fas:fa-acount A"]', icon_packs={"fas": "test"})
    [diagnostic] = caught.value.diagnostics
    assert (diagnostic.code, diagnostic.line) == ("mermaid/icon-unknown", 2)
    assert "fas:fa-account" in diagnostic.hint


@pytest.mark.browser
@pytest.mark.parametrize(
    "source",
    [
        'flowchart TB\n a["fas:fa-member Customer"]',  # member -> person -> account
        'flowchart TB\n a@{ icon: "test:person", label: "Customer" }',
        "architecture-beta\n service db(test:account)[Database]",
    ],
)
def test_icon_keeps_its_colours_unless_monochrome(browser_session, icons, source: str) -> None:
    def paint(**options) -> dict[str, str]:
        result = render_pele(browser_session, source, icon_packs={"fas": "test"}, **options)
        assert result.icon_packs == {"test": 1700000000}
        with browser_session.page({"/": "<!doctype html>" + result.svg}) as page:
            path = page.locator("svg.pele-icon path")
            assert path.get_attribute("d") == "M2 2h20v20H2z"
            return path.evaluate("""path => {
                const {color, fill, stroke, strokeWidth} = getComputedStyle(path);
                return {color, fill, stroke, strokeWidth};
            }""")

    coloured = paint()
    assert (coloured["stroke"], coloured["strokeWidth"]) == ("rgb(0, 170, 119)", "3px")
    monochrome = paint(monochrome_icons=True)
    assert monochrome["fill"] == monochrome["stroke"] == monochrome["color"]


@pytest.mark.browser
def test_architecture_builtin_icon_draws_without_a_pack(browser_session) -> None:
    svg = render_pele(browser_session, "architecture-beta\n service db(database)[DB]").svg
    root = ET.fromstring(svg)
    [icon] = [e for e in root.iter(f"{SVG}svg") if "pele-icon" in e.get("class", "").split()]
    assert len(icon)


@pytest.mark.browser
def test_inlined_icons_use_their_own_gradients(browser_session, icons) -> None:
    packs = {"fas": "test"}
    customer = render_pele(
        browser_session,
        'flowchart TB\n a["fas:fa-account A"] --> b["fas:fa-account B"]',
        icon_packs=packs,
        svg_id="customer",
    ).svg
    store = render_pele(
        browser_session, 'flowchart TB\n c["fas:fa-store C"]', icon_packs=packs, svg_id="store"
    ).svg
    with browser_session.page({"/": "<!doctype html>" + customer + store}) as page:
        gradients = page.locator("svg.pele-icon path").evaluate_all(r"""
            paths => paths.map(path => {
                const id = getComputedStyle(path).fill.match(/^url\("#([^"]+)"\)$/)?.[1];
                const gradient = document.getElementById(id ?? '');
                return [
                    id,
                    path.closest('body > svg').contains(gradient),
                    gradient?.querySelector('stop')?.getAttribute('stop-color'),
                ];
            })
        """)
    assert [found[1:] for found in gradients] == [[True, "red"], [True, "red"], [True, "green"]]
    assert len({found[0] for found in gradients}) == 3


@pytest.mark.browser
def test_legend_samples_a_node_and_names_a_role_no_element_has(browser_session) -> None:
    # The edge carries the role too, and comes first in the document.
    source = (
        "flowchart LR\n %% legend: app Service | data Store\n a e1@--> b\n"
        " classDef app fill:#ff0000\n class a,e1 app"
    )
    result = render_pele(browser_session, source)
    root = ET.fromstring(result.svg)
    [key] = [e for e in root.iter() if e.get("class") == "legend"]
    assert "".join(key.itertext()).split() == ["Service", "Store"]
    swatch = key.find(f"{SVG}g[@class='app']/{SVG}rect")
    assert swatch is not None and swatch.get("fill") == "rgb(255, 0, 0)"
    [diagnostic] = result.warnings
    assert (diagnostic.code, diagnostic.line) == ("mermaid/legend-role-unused", 2)


@pytest.mark.browser
def test_named_edge_group_carries_its_class(browser_session) -> None:
    source = "flowchart LR\n a read@--> b\n a --> c\n class read data"
    root = ET.fromstring(render_pele(browser_session, source).svg)
    classes = {
        group.get("data-id"): group.get("class", "").split()
        for group in root.iter(f"{SVG}g")
        if "pele-edge" in group.get("class", "").split()
    }
    assert [edge for edge, names in classes.items() if "data" in names] == ["read"]


@pytest.mark.browser
@pytest.mark.parametrize(
    ("scheme", "expected"),
    [
        (
            "light",
            {
                "thick edge": "rgb(37, 99, 235)",
                "title": "rgb(15, 23, 42)",
                "description": "rgb(71, 85, 105)",
                "role fill": "rgb(239, 246, 255)",
                "role stroke": "rgb(37, 99, 235)",
                "classDef fill": "rgb(255, 0, 0)",
                "logo chip": "rgba(0, 0, 0, 0)",
                "logo chip stroke": "none",
            },
        ),
        (
            "dark",
            {
                "role fill": "rgb(28, 45, 70)",
                "classDef fill": "rgb(255, 0, 0)",
                "logo chip": "rgb(226, 232, 240)",
                "logo chip stroke": "none",
            },
        ),
    ],
)
def test_archify_colours_roles_and_class_defs_win(
    browser_session, icons, scheme: str, expected: dict[str, str]
) -> None:
    source = (
        'flowchart LR\n a["<b>Title</b><br/>description"] ==> b[Service]\n a --> c[Hot]\n'
        ' d@{ icon: "test:account", label: "Logo" }\n'
        " class b app\n classDef hot fill:#ff0000\n class c hot"
    )
    svg = render_pele(browser_session, source, preset="archify").svg
    probes = {
        "thick edge": (".pele-edge > path[stroke-width='2.5']", "stroke"),
        "title": (".pele-node[data-id='a'] .pele-label > [font-weight]", "fill"),
        "description": (".pele-node[data-id='a'] .pele-label > :not([font-weight])", "fill"),
        "role fill": (".pele-node[data-id='b'] > :first-child", "fill"),
        "role stroke": (".pele-node[data-id='b'] > :first-child", "stroke"),
        "classDef fill": (".pele-node[data-id='c'] > :first-child", "fill"),
        "logo chip": (".icon-chip", "fill"),
        "logo chip stroke": (".icon-chip", "stroke"),
    }
    page_files = {"/": "<!doctype html>" + svg}
    with browser_session.page(page_files, color_scheme=scheme) as page:
        paint = page.evaluate(
            """probes => Object.fromEntries(Object.entries(probes).map(([name, [css, key]]) =>
                [name, getComputedStyle(document.querySelector(css))[key]]))""",
            {name: probes[name] for name in expected},
        )
    assert paint == expected


@pytest.mark.browser
def test_single_colour_icon_takes_its_label_colour(browser_session, icons) -> None:
    source = (
        'flowchart TB\n a["fas:fa-badge A"]\n b@{ icon: "test:badge", label: "B" }\n'
        ' c@{ icon: "test:badge", label: "C" }\n style a color:#ff0000\n style b color:#0000ff'
    )
    svg = render_pele(browser_session, source, icon_packs={"fas": "test"}).svg
    with browser_session.page({"/": "<!doctype html>" + svg}) as page:
        fills = page.evaluate("""() => Object.fromEntries([...document.querySelectorAll(
            '.pele-node')].map(node => [node.dataset.id,
            getComputedStyle(node.querySelector('svg.pele-icon rect')).fill]))""")
    assert fills == {"a": "rgb(255, 0, 0)", "b": "rgb(0, 0, 255)", "c": "rgb(31, 31, 31)"}


@pytest.mark.browser
def test_dark_variant_paints_pele_output_in_its_dark_palette(browser_session) -> None:
    svg = render_pele(browser_session, "flowchart TB\n a --> b", svg_id="d").svg
    with browser_session.page({"/": "<!doctype html>" + pele_dark(svg, "d")}) as page:
        fill = page.locator(".pele-node[data-id='a'] > :first-child").evaluate(
            "shape => getComputedStyle(shape).fill"
        )
    assert fill == "rgb(28, 27, 26)"


@pytest.mark.browser
def test_font_lays_text_out_and_travels_inside_the_svg(browser_session, tmp_path: Path) -> None:
    font = _font(tmp_path / "test.ttf")
    graph = "flowchart LR\n a[abcdefghijklmnopqrstuvwxyz] --> b[label]"
    config = {"fontFamily": '"Test & Face"'}
    first = render_pele(browser_session, graph, config=config, font_files=[font])
    root = ET.fromstring(first.svg)  # well-formed although the family name holds `&`
    css = "".join(style.text or "" for style in root.iter(f"{SVG}style"))
    assert '@font-face{font-family:"Test & Face"' in css
    assert not first.warnings
    fallback = render_pele(browser_session, graph, config=config)
    assert root.get("viewBox") != ET.fromstring(fallback.svg).get("viewBox")
    unnamed = render_pele(browser_session, graph, font_files=[font])
    assert [warning.code for warning in unnamed.warnings] == ["mermaid/font-unused"]


@pytest.mark.browser
def test_render_is_the_same_whatever_rendered_before(
    browser_session, icons, tmp_path: Path
) -> None:
    graph = "flowchart TB\n a --> b"
    packs = {"fas": "test"}
    font = {"font_files": [_font(tmp_path / "test.ttf")], "config": {"fontFamily": '"Test & Face"'}}
    renders: dict[str, tuple[str, dict]] = {
        **{name: (source, {}) for name, source in EVERY_TYPE.items()},
        "icon": ('flowchart TB\n a@{ icon: "test:account", label: "A" }', {}),
        "monochrome": (
            'flowchart TB\n a["fas:fa-badge B"]',
            {"icon_packs": packs, "monochrome_icons": True},
        ),
        "preset": (graph, {"preset": "archify"}),
        "legend": ("flowchart TB\n %% legend: app Service\n a --> b\n class a app", {}),
        "font": (graph, font),
    }

    def sweep(names) -> dict[str, str]:
        return {
            name: render_pele(browser_session, renders[name][0], **renders[name][1]).svg
            for name in names
        }

    first = sweep(renders)
    second = sweep(reversed(renders))
    assert [name for name in renders if first[name] != second[name]] == []
