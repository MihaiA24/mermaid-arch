from __future__ import annotations

import json
import math
import re
import struct
import xml.etree.ElementTree as ET
from base64 import b64encode
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path

import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

from mermaid_arch.browser import BrowserSession, svg_to_pdf, svg_to_png
from mermaid_arch.checks import check_svg, svg_size
from mermaid_arch.mermaid import _JS_HELPERS, load_preset, merge_config, render_mermaid
from mermaid_arch.models import DiagramError, Engine, RenderOptions, Source
from mermaid_arch.pipeline import Result, render_source


@pytest.mark.parametrize(
    ("svg", "code"),
    [
        ("broken", "svg/malformed"),
        ('<svg viewBox="0 0 20 0"><path d="M0 0"/></svg>', "svg/empty"),
        ('<svg viewBox="0 0 20 20"><defs><path d="M0 0"/></defs></svg>', "svg/empty"),
        ('<svg viewBox="0 0 500 2500"><rect width="10" height="100"/></svg>', "svg/aspect-ratio"),
    ],
)
def test_svg_checks(svg: str, code: str) -> None:
    assert [d.code for d in check_svg(svg)] == [code]


@pytest.mark.parametrize("box", ["0 0 50 228", "0 0 1264 148"])
def test_lopsided_diagram_that_fits_a_screen_is_not_flagged(box: str) -> None:
    assert check_svg(f'<svg viewBox="{box}"><rect width="10" height="10"/></svg>') == []


@pytest.mark.browser
def test_raster_preserves_dimensions_and_pixels_after_resizing(browser_session) -> None:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="100%" viewBox="4 -49 101.3 75.15">'
        '<rect x="8" y="0" width="5" height="5" fill="red"/></svg>'
    )
    svg_to_png(browser_session, svg, scale=0.5, background="transparent")
    images = []
    for scale in (1, 1.5, 2):
        png = svg_to_png(browser_session, svg, scale=scale, background="transparent")
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        size = (math.ceil(101.3 * scale), math.ceil(75.15 * scale))
        assert struct.unpack(">II", png[16:24]) == size
        assert png[25] == 6  # RGBA, not a flattened canvas.
        images.append([b64encode(png).decode(), scale])
    with browser_session.page({"/": "<!doctype html>"}) as page:
        pixels = page.evaluate(
            """images => Promise.all(images.map(async ([encoded, scale]) => {
                const blob = await (await fetch(`data:image/png;base64,${encoded}`)).blob();
                const bitmap = await createImageBitmap(blob);
                const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
                const ctx = canvas.getContext('2d');
                ctx.drawImage(bitmap, 0, 0);
                return [[6 * scale, 51 * scale], [0, 0]].map(
                    ([x, y]) => Array.from(ctx.getImageData(x, y, 1, 1).data)
                );
            }))""",
            images,
        )
    assert pixels == [[[255, 0, 0, 255], [0, 0, 0, 0]]] * len(images)


@pytest.mark.browser
def test_pdf_renders_diagram(browser_session) -> None:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="4 -49 100 150">'
        '<rect x="10" y="0" width="30" height="30"/></svg>'
    )
    assert svg_to_pdf(browser_session, svg).startswith(b"%PDF-")


def test_oversize_png_fails_before_browser_launch() -> None:
    svg = '<svg viewBox="0 0 9000 100"><rect width="9000" height="100"/></svg>'
    with BrowserSession() as session, pytest.raises(DiagramError) as caught:
        svg_to_png(session, svg)
    assert caught.value.diagnostics[0].code == "png/too-large"
    assert "--scale" in caught.value.diagnostics[0].hint


@pytest.mark.parametrize(
    ("source", "suggestion"),
    [
        ('flowchart TB\n a@{ icon: "test:acount" }', "test:account"),
        ("flowchart TB\n a@{ icon: test:acount }", "test:account"),
        ("architecture-beta\n service db(test:acount)[Database]", "test:account"),
        ('flowchart TB\n a["fas:fa-acount Customer"]', "fas:fa-account"),
    ],
)
def test_unknown_icon_is_rejected_with_line_and_suggestion(
    icons, source: str, suggestion: str
) -> None:
    with BrowserSession() as session, pytest.raises(DiagramError) as caught:
        render_mermaid(session, source, icon_packs={"fas": "test"})
    [diagnostic] = caught.value.diagnostics
    assert (diagnostic.code, diagnostic.line) == ("mermaid/icon-unknown", 2)
    assert suggestion in diagnostic.hint


@pytest.mark.browser
def test_label_icon_keeps_its_colours_unless_monochrome(browser_session, icons) -> None:
    source = 'flowchart TB\n a["fas:fa-member Customer"]'  # member -> person -> account

    def paint(**options) -> dict[str, str]:
        svg = render_mermaid(browser_session, source, icon_packs={"fas": "test"}, **options).svg
        with browser_session.page({"/": "<!doctype html>" + svg}) as page:
            path = page.locator("svg.label-icon path")
            assert path.get_attribute("d") == "M2 2h20v20H2z"
            return path.evaluate("""path => {
                const {color, fill, stroke, strokeWidth} = getComputedStyle(path);
                return {color, fill, stroke, strokeWidth};
            }""")

    coloured = paint()
    assert coloured["stroke"] == "rgb(0, 170, 119)"
    assert coloured["strokeWidth"] == "3px"
    monochrome = paint(monochrome_icons=True)
    assert monochrome["fill"] == monochrome["stroke"] == monochrome["color"]


@pytest.mark.browser
def test_label_icon_shapes_keep_their_authored_paint(browser_session, icons) -> None:
    source = 'flowchart TB\n a["fas:fa-badge Badge"]'
    svg = render_mermaid(browser_session, source, icon_packs={"fas": "test"}).svg
    with browser_session.page({"/": "<!doctype html>" + svg}) as page:
        circle, rect, bare, stroked = page.locator(
            "svg.label-icon :is(circle, rect, path)"
        ).evaluate_all(
            """shapes => shapes.map(shape => {
                const {color, fill, stroke, strokeWidth} = getComputedStyle(shape);
                return {color, fill, stroke, strokeWidth};
            })"""
        )
    assert (circle["fill"], circle["stroke"]) == ("rgb(225, 29, 72)", "none")
    assert (rect["fill"], rect["stroke"]) == (rect["color"], "none")  # unpainted
    assert bare["stroke"] == "none"  # its own `stroke="none"` beats the group's
    assert (stroked["stroke"], stroked["strokeWidth"]) == ("rgb(0, 170, 119)", "2px")


@pytest.mark.browser
def test_inlined_label_icons_use_their_own_gradients(browser_session, icons) -> None:
    customer = render_mermaid(
        browser_session,
        'flowchart TB\n a["fas:fa-account Customer"]',
        icon_packs={"fas": "test"},
        svg_id="customer",
    ).svg
    store = render_mermaid(
        browser_session,
        'flowchart TB\n b["fas:fa-store Store"]',
        icon_packs={"fas": "test"},
        svg_id="store",
    ).svg
    with browser_session.page({"/": "<!doctype html>" + customer + store}) as page:
        gradients = page.locator("svg.label-icon path").evaluate_all(r"""
            paths => paths.map(path => {
                const id = getComputedStyle(path).fill.match(/^url\("#([^"]+)"\)$/)?.[1];
                const gradient = document.getElementById(id ?? '');
                return [
                    path.closest('body > svg').contains(gradient),
                    gradient?.querySelector('stop')?.getAttribute('stop-color')
                ];
            })
        """)
    assert gradients == [[True, "red"], [True, "green"]]


@pytest.mark.browser
def test_architecture_icon_after_space(browser_session, icons) -> None:
    source = "architecture-beta\n service db (test:account)[Database]"
    root = ET.fromstring(render_mermaid(browser_session, source).svg)
    assert any(element.get("d") == "M2 2h20v20H2z" for element in root.iter())


@pytest.mark.browser
def test_label_text_is_not_an_icon(browser_session, icons) -> None:
    source = (
        'flowchart LR\n api["Graph API (localhost:5050)"] --> db["Neo4j (bolt:7687)"]\n'
        ' web["Ports, icon: http:80"]\n'
        ' note@{ shape: rect, label: "Note, icon: http:81" }'
    )
    svg = render_mermaid(browser_session, source).svg
    assert "(localhost:5050)" in svg
    assert "icon: http:80" in svg
    assert "icon: http:81" in svg


@pytest.mark.browser
def test_mermaid_html_labels_icons_and_determinism(browser_session, icons) -> None:
    source = (
        'flowchart TB\n a@{ icon: "test:person", form: "rounded", '
        'label: "Person<br/>customer" } --> b[API]'
    )
    first = render_mermaid(browser_session, source)
    second = render_mermaid(browser_session, source)
    root = ET.fromstring(first.svg)
    assert root.tag.endswith("}svg")
    assert root.get("viewBox")
    assert "customer" in "".join(root.itertext())
    assert "<path" in first.svg
    assert first.svg == second.svg
    assert not first.warnings
    assert first.icon_packs == {"test": 1700000000}
    assert any(
        line.startswith("<foreignObject") and line.endswith("</foreignObject>")
        for line in first.svg.splitlines()
    )
    assert render_mermaid(browser_session, source, theme="dark").svg != first.svg


@pytest.mark.browser
@pytest.mark.parametrize("preset", [None, "archify"])
@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("html_labels", [True, False])
def test_icon_and_image_node_labels_keep_the_canvas_background(
    browser_session, icons, preset: str | None, scheme: str, html_labels: bool
) -> None:
    source = (
        'flowchart LR\n a@{ icon: "test:account", label: "Person<br/>customer" }\n'
        """ b@{ img: "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg'/%3E", """
        'label: "Store", w: 24, h: 24 }\n'
        " a -->|request| b"
    )
    theme = "dark" if scheme == "dark" else None
    result = render_mermaid(
        browser_session, source, theme=theme, preset=preset, config={"htmlLabels": html_labels}
    )
    with browser_session.page({"/": f"<!doctype html>{result.svg}"}, color_scheme=scheme) as page:
        if html_labels:
            computed = "element => getComputedStyle(element).backgroundColor"
            captions, edge = (".labelBkg", "p"), ".edgeLabel p"
        else:
            computed = "element => getComputedStyle(element).fill"
            captions, edge = ("rect.background",), ".edgeLabel rect.background"
        transparent = "rgba(0, 0, 0, 0)"
        for shape in (".icon-shape", ".image-shape"):
            for caption in captions:
                assert page.locator(f"{shape} {caption}").evaluate(computed) == transparent
        assert page.locator(edge).evaluate(computed) not in (transparent, "none")


@pytest.mark.browser
@pytest.mark.parametrize("frontmatter", [False, True])
def test_user_css_beats_the_caption_background_reset(browser_session, icons, frontmatter) -> None:
    css = ".icon-shape p { background-color: gold; }"
    source = (
        'flowchart LR\n a@{ icon: "test:account", label: "A" }\n'
        """ b@{ img: "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg'/%3E", """
        'label: "B", w: 24, h: 24 }'
    )
    if frontmatter:
        source = f'---\nconfig:\n  themeCSS: "{css}"\n---\n{source}'
    config = {"htmlLabels": True} if frontmatter else {"htmlLabels": True, "themeCSS": css}
    svg = render_mermaid(browser_session, source, config=config).svg
    with browser_session.page({"/": f"<!doctype html>{svg}"}) as page:
        computed = "element => getComputedStyle(element).backgroundColor"
        assert page.locator(".icon-shape p").evaluate(computed) == "rgb(255, 215, 0)"
        assert page.locator(".image-shape p").evaluate(computed) == "rgba(0, 0, 0, 0)"


@pytest.mark.browser
@pytest.mark.parametrize(
    "prefix", ["", "---\ntitle: Test\n---\n", '%%{init: {"theme":"dark"}}%%\n', "%% comment\n\n"]
)
def test_parse_error_reports_original_file_line(browser_session, prefix: str) -> None:
    source = prefix + "flowchart TB\n a --> \n b -->> c ]]"
    with pytest.raises(DiagramError) as caught:
        render_mermaid(browser_session, source)
    [diagnostic] = caught.value.diagnostics
    assert diagnostic.code == "mermaid/parse"
    assert diagnostic.line == source.count("\n") + 1


@pytest.mark.browser
def test_bundled_elk_lays_out_and_an_unknown_layout_is_disclosed(browser_session) -> None:
    graph = "flowchart TB\n a --> b\n a --> c\n b --> d\n c --> d\n a --> d"
    dagre = render_mermaid(browser_session, graph)
    elk = render_mermaid(browser_session, "---\nconfig:\n  layout: elk\n---\n" + graph)
    unknown = render_mermaid(browser_session, "---\nconfig:\n  layout: nope\n---\n" + graph)
    assert not elk.warnings
    assert elk.svg != dagre.svg
    assert [d.code for d in unknown.warnings] == ["mermaid/layout-unsupported"]
    assert unknown.svg == dagre.svg


@pytest.mark.browser
def test_shared_config_sits_under_frontmatter_and_pins_the_theme(browser_session) -> None:
    config = {"theme": "base", "themeCSS": ".node > rect { stroke-width: 7.25px; }"}
    graph = "flowchart TB\n a --> b"
    shared = render_mermaid(browser_session, graph, config=config)
    assert "stroke-width:7.25px" in shared.svg
    assert render_mermaid(browser_session, graph, theme="dark", config=config).svg == shared.svg
    own = "---\nconfig:\n  themeCSS: '.node rect { stroke-width: 9.25px; }'\n---\n" + graph
    overridden = render_mermaid(browser_session, own, config=config)
    assert "stroke-width:9.25px" in overridden.svg
    assert "stroke-width:7.25px" not in overridden.svg
    assert not overridden.warnings
    on_preset = render_mermaid(browser_session, own, config=config, preset="archify")
    assert "stroke-width:9.25px" in on_preset.svg
    assert "--blue-fill" in on_preset.svg
    assert "stroke-width:7.25px" not in on_preset.svg


@pytest.mark.browser
def test_css_pruning_preserves_negated_hover(browser_session) -> None:
    svg = render_mermaid(
        browser_session,
        "flowchart LR\n a --> b\n class a probe",
        config={"themeCSS": ".probe:not(.probe:hover) rect {stroke-width:7.25px}"},
    ).svg
    with browser_session.page({"/": f"<!doctype html>{svg}"}) as page:
        shape = page.locator(".probe > rect.label-container")
        assert shape.evaluate("el => getComputedStyle(el).strokeWidth") == "7.25px"
        page.locator(".node.probe").hover()
        assert shape.evaluate("el => getComputedStyle(el).strokeWidth") != "7.25px"


@pytest.mark.browser
def test_css_pruning_ignores_comments_inside_and_between_rules(browser_session) -> None:
    html = """<!doctype html><svg>
        <style>
            /* } ; */ @media (min-width: 1px) {
                .absent { fill: red; }
                .live/* ; } */[data-tag="/*literal*/"] { fill: green; }
            }
        </style>
        <rect class="live" data-tag="/*literal*/" width="10" height="10"/>
    </svg>"""
    with browser_session.page({"/": html}) as page:
        paint, rule_count = page.evaluate(f"""() => {{
            {_JS_HELPERS}
            const root = document.querySelector('svg');
            pruneStyles(root);
            return [getComputedStyle(root.querySelector('rect')).fill,
                    root.querySelector('style').sheet.cssRules[0].cssRules.length];
        }}""")
    assert paint == "rgb(0, 128, 0)"
    assert rule_count == 1


@pytest.mark.browser
def test_theme_css_discarded_by_mermaid_is_disclosed(browser_session) -> None:
    source = (
        "---\nconfig:\n  themeCSS: '.node > rect { stroke-width: 7.25px; }'\n---\n"
        "flowchart TB\n a --> b"
    )
    [diagnostic] = render_mermaid(browser_session, source).warnings
    assert (diagnostic.code, diagnostic.line) == ("mermaid/theme-css-dropped", 3)


@pytest.mark.browser
def test_theme_css_root_addresses_the_svg(browser_session) -> None:
    source = "---\nconfig:\n  themeCSS: ':root { --paper: 7; }'\n---\nflowchart TB\n a --> b"
    assert "#mermaid-arch{--paper:7;}" in render_mermaid(browser_session, source).svg


@pytest.mark.browser
def test_svg_id_names_the_root_and_scopes_its_css(browser_session) -> None:
    source = "---\nconfig:\n  themeCSS: ':root { --paper: 7; }'\n---\nflowchart TB\n a --> b"
    light = render_mermaid(browser_session, source, svg_id="light").svg
    dark = render_mermaid(browser_session, source, svg_id="dark").svg
    assert (ET.fromstring(light).get("id"), ET.fromstring(dark).get("id")) == ("light", "dark")
    assert "#light{--paper:7;}" in light
    assert "#dark{--paper:7;}" in dark
    assert "#light" not in dark


@pytest.mark.browser
def test_named_edge_path_carries_its_class(browser_session) -> None:
    source = "flowchart LR\n a read@--> b\n a --> c\n class read data"
    root = ET.fromstring(render_mermaid(browser_session, source).svg)
    classes = {
        path.get("data-id"): path.get("class", "").split()
        for path in root.iter("{http://www.w3.org/2000/svg}path")
        if path.get("data-edge")
    }
    assert [edge for edge, names in classes.items() if "data" in names] == ["read"]


@pytest.mark.browser
def test_legend_draws_a_key_and_names_a_role_no_element_has(browser_session) -> None:
    graph = "flowchart LR\n a --> b\n class a app"
    legend = "flowchart LR\n %% legend: app Service | data Store\n" + graph.split("\n", 1)[1]
    plain = ET.fromstring(render_mermaid(browser_session, graph).svg)
    result = render_mermaid(browser_session, legend)
    keyed = ET.fromstring(result.svg)
    [key] = [e for e in keyed.iter() if e.get("class") == "legend"]
    assert "".join(key.itertext()).split() == ["Service", "Store"]
    height = float(plain.get("viewBox").split()[3])
    assert float(keyed.get("viewBox").split()[3]) > height
    [diagnostic] = result.warnings
    assert (diagnostic.code, diagnostic.line) == ("mermaid/legend-role-unused", 2)
    assert "'data'" in diagnostic.message


@pytest.mark.browser
def test_legend_swatches_follow_custom_dark_node_paint(browser_session) -> None:
    svg = render_mermaid(
        browser_session,
        "flowchart LR\n %% legend: app Service\n a --> b\n class a app",
        config={
            "themeCSS": ".node.app > rect {fill:#abc; stroke:#123}"
            "@media (prefers-color-scheme: dark) {"
            " .node.app > rect {fill:#345; stroke:#def; stroke-dasharray:3 2}"
            "}"
        },
    ).svg
    for scheme, expected in (
        ("light", ["rgb(170, 187, 204)", "rgb(17, 34, 51)", "none"]),
        ("dark", ["rgb(51, 68, 85)", "rgb(221, 238, 255)", "3px, 2px"]),
    ):
        with browser_session.page({"/": f"<!doctype html>{svg}"}, color_scheme=scheme) as page:
            shapes = page.locator(".node.app > rect.label-container, .legend rect")
            paints = shapes.evaluate_all("""elements =>
                elements.map(el => {
                    const {fill, stroke, strokeDasharray} = getComputedStyle(el);
                    return [fill, stroke, strokeDasharray];
                })""")
        assert paints == [expected, expected]


@pytest.mark.browser
@pytest.mark.parametrize(
    ("preset", "property_name"), [(None, "fill"), ("archify", "fill"), ("archify", "--fill")]
)
def test_dark_legend_leaves_authored_swatch_css_in_control(
    browser_session, preset: str | None, property_name: str
) -> None:
    source = "flowchart LR\n %% legend: app Service\n a --> b\n class a app"
    css = (
        ".node.app > rect.label-container {fill:#abc!important}"
        f" .legend rect {{{property_name}:#fff}}"
        "@media (prefers-color-scheme: dark) {"
        " .node.app > rect.label-container {fill:#345!important}"
        f" .legend rect {{{property_name}:#abc}}"
        "}"
    )
    svg = render_mermaid(browser_session, source, preset=preset, config={"themeCSS": css}).svg
    for scheme, expected in (
        ("light", ["rgb(170, 187, 204)", "rgb(255, 255, 255)"]),
        ("dark", ["rgb(51, 68, 85)", "rgb(170, 187, 204)"]),
    ):
        with browser_session.page({"/": f"<!doctype html>{svg}"}, color_scheme=scheme) as page:
            shapes = page.locator(".node.app > rect.label-container, .legend rect")
            fills = shapes.evaluate_all("shapes => shapes.map(r => getComputedStyle(r).fill)")
            assert fills == expected


@pytest.mark.browser
@pytest.mark.parametrize(
    ("role", "node_dash", "legend_dash"),
    [
        ("app", "none", "none"),
        ("new", "6px, 4px", "3px, 2px"),
        ("later", "2px, 4px", "1.5px, 2px"),
        ("planned", "4px, 4px", "2px, 2px"),
    ],
)
def test_archify_dark_legend_tracks_custom_node_paint_and_keeps_short_dashes(
    browser_session, role: str, node_dash: str, legend_dash: str
) -> None:
    source = f"flowchart LR\n %% legend: {role} Service\n a --> b\n class a {role}"
    css = f"@media (prefers-color-scheme: dark) {{.node.{role} {{--fill:#344556; --stroke:#def}}}}"
    svg = render_mermaid(browser_session, source, preset="archify", config={"themeCSS": css}).svg
    with browser_session.page({"/": f"<!doctype html>{svg}"}, color_scheme="dark") as page:
        shapes = page.locator(f".node.{role} > rect.label-container, .legend rect")
        assert shapes.evaluate_all(
            """shapes => shapes.map(r => {
                const {fill, stroke, strokeDasharray} = getComputedStyle(r);
                return [fill, stroke, strokeDasharray];
            })"""
        ) == [
            ["rgb(52, 69, 86)", "rgb(221, 238, 255)", node_dash],
            ["rgb(52, 69, 86)", "rgb(221, 238, 255)", legend_dash],
        ]


@pytest.mark.browser
@pytest.mark.parametrize("look", ["classic", "handDrawn"])
def test_archify_dark_legend_follows_a_node_with_the_same_paint_in_both_schemes(
    browser_session, look: str
) -> None:
    source = "flowchart LR\n %% legend: app Service\n a --> b\n class a app"
    css = ":is(.node,.rough-node).app {--fill:#344556; --stroke:#def}"
    svg = render_mermaid(
        browser_session, source, preset="archify", config={"look": look, "themeCSS": css}
    ).svg
    with browser_session.page({"/": f"<!doctype html>{svg}"}, color_scheme="dark") as page:
        paint = page.locator(".legend rect").evaluate(
            """swatch => {
                const {fill, stroke} = getComputedStyle(swatch);
                return [fill, stroke];
            }"""
        )
        assert paint == ["rgb(52, 69, 86)", "rgb(221, 238, 255)"]


def test_malformed_legend_entry_is_rejected_with_its_line() -> None:
    source = "flowchart LR\n %% legend: app Service | Store\n a --> b"
    with BrowserSession() as session, pytest.raises(DiagramError) as caught:
        render_mermaid(session, source)
    [diagnostic] = caught.value.diagnostics
    assert (diagnostic.code, diagnostic.line) == ("mermaid/legend", 2)


@pytest.mark.parametrize(
    ("directive", "first", "second"),
    [("legend", "app Service", "Store"), ("legend-arrows", "main path", "secondary path")],
)
def test_duplicate_legend_directive_is_rejected_with_its_line(
    directive: str, first: str, second: str
) -> None:
    source = f"flowchart LR\n a --> b\n %% {directive}: {first}\n %% {directive}: {second}"
    with BrowserSession() as session, pytest.raises(DiagramError) as caught:
        render_mermaid(session, source)
    [diagnostic] = caught.value.diagnostics
    assert (diagnostic.code, diagnostic.line) == ("mermaid/legend", 4)
    assert diagnostic.hint == f"keep all entries in one `%% {directive}:` directive"


@pytest.mark.parametrize("name", ["unknown", "../archify"])
def test_load_preset_rejects_names_outside_the_bundled_choices(name: str) -> None:
    with pytest.raises(ValueError, match="choose from: archify"):
        load_preset(name)


def test_config_merges_over_a_preset_key_by_key() -> None:
    preset = {"flowchart": {"padding": 20, "nodeSpacing": 64}, "themeCSS": ".a {}"}
    config = {"flowchart": {"padding": 8}, "themeCSS": ".b {}", "theme": "dark"}
    assert merge_config(preset, config) == {
        "flowchart": {"padding": 8, "nodeSpacing": 64},
        "themeCSS": ".a {}\n.b {}",
        "theme": "dark",
    }


@pytest.mark.browser
@pytest.mark.parametrize(
    ("source", "box_fill", "label_count"),
    [
        ("flowchart LR\n a[Service]\n class a app", "rgb(28, 45, 70)", 1),
        ("classDiagram\n class Service {\n +name\n +launch()\n }", "rgb(30, 41, 59)", 3),
    ],
)
def test_archify_svg_node_labels_contrast_with_dark_boxes(
    browser_session, source: str, box_fill: str, label_count: int
) -> None:
    result = render_mermaid(browser_session, source, config={"htmlLabels": False}, preset="archify")
    with browser_session.page({"/": f"<!doctype html>{result.svg}"}, color_scheme="dark") as page:
        fills = page.locator(".node > .label-container, .node text .text-inner-tspan").evaluate_all(
            "elements => elements.map(element => getComputedStyle(element).fill)"
        )
    assert fills == [box_fill] + ["rgb(203, 213, 225)"] * label_count


@pytest.mark.browser
def test_archify_colours_every_node_shape_but_markers_and_text(browser_session) -> None:
    bundle = (files("mermaid_arch") / "assets" / "mermaid.min.js").read_text(encoding="utf-8")
    # Start, stop, junction and fork: Mermaid drops their class or paints them inline.
    # Plain text has no outline.
    unboxed = {"sm-circ", "fr-circ", "f-circ", "fork", "text"}
    shapes = sorted(set(re.findall(r'shortName:"([\w-]+)"', bundle)) - unboxed)
    assert len(shapes) > 40
    nodes = "".join(f" n{index}@{{ shape: {shape} }}\n" for index, shape in enumerate(shapes))
    roles = ",".join(f"n{index}" for index in range(len(shapes)))
    svg = render_mermaid(
        browser_session, f"flowchart LR\n{nodes} class {roles} app", preset="archify"
    ).svg
    with browser_session.page({"/": f"<!doctype html>{svg}"}) as page:
        paint = page.evaluate("""() => [...document.querySelectorAll(
            '.node :is(path, circle, ellipse, rect, polygon, line)')]
            .filter(shape => !shape.closest('.label'))
            .map(shape => {
                const {fill, stroke} = getComputedStyle(shape);
                return [shape.closest('.node').id.split('-').at(-2), fill, stroke];
            })""")
    blue = "rgb(37, 99, 235)"
    fills = {"rgb(239, 246, 255)", blue}  # cross-circ's cross shares the stop marker's solid disc
    wrong = {
        shapes[int(node[1:])] for node, fill, stroke in paint if stroke != blue or fill not in fills
    }
    assert wrong == set()


@pytest.mark.browser
def test_top_level_font_family_overrides_archify(browser_session) -> None:
    result = render_mermaid(
        browser_session,
        "flowchart LR\n a[Service]",
        config={"fontFamily": "Georgia, serif"},
        preset="archify",
    )
    with browser_session.page({"/": f"<!doctype html>{result.svg}"}) as page:
        family = page.locator(".nodeLabel p").evaluate(
            "label => getComputedStyle(label).fontFamily"
        )
    assert family == "Georgia, serif"


def _font(path: Path, family: str = "Test & Face", *, italic: bool = False) -> Path:
    """A TrueType font, family `family`, with a wide square for every letter a to z."""
    letters = [chr(code) for code in range(ord("a"), ord("z") + 1)]
    names = [".notdef", *letters]
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder(names)
    builder.setupCharacterMap({ord(letter): letter for letter in letters})
    glyphs = {}
    for name in names:
        pen = TTGlyphPen(None)
        pen.moveTo((0, 0))
        pen.lineTo((0, 700))
        pen.lineTo((900, 700))
        pen.lineTo((900, 0))
        pen.closePath()
        glyphs[name] = pen.glyph()
    builder.setupGlyf(glyphs)
    builder.setupHorizontalMetrics({name: (1000, 0) for name in names})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    if italic:
        builder.font["head"].macStyle = 2
    builder.setupNameTable({"familyName": family, "styleName": "Italic" if italic else "Regular"})
    builder.setupOS2(fsSelection=int(italic))
    builder.setupPost()
    builder.save(path)
    return path


@pytest.mark.browser
@pytest.mark.parametrize("family", ["Test & Face", "Tést Face"])
def test_font_lays_text_out_and_travels_inside_the_svg(
    browser_session, tmp_path: Path, family: str
) -> None:
    font = _font(tmp_path / "test.ttf", family)
    graph = "flowchart LR\n a[abcdefghijklmnopqrstuvwxyz] --> b[label]"  # wider than the minimum
    config = {"fontFamily": f'"{family}"', "themeVariables": {"fontFamily": f'"{family}"'}}
    first = render_mermaid(browser_session, graph, config=config, font_files=[font])
    root = ET.fromstring(first.svg)  # well-formed although the family name holds `&`
    css = "".join(style.text or "" for style in root.iter("{http://www.w3.org/2000/svg}style"))
    assert f'@font-face{{font-family:"{family}"' in css
    assert "data:font/woff2;base64," in css
    assert not first.warnings
    assert render_mermaid(browser_session, graph, config=config, font_files=[font]) == first
    fallback = render_mermaid(browser_session, graph, config=config)
    assert root.get("viewBox") != ET.fromstring(fallback.svg).get("viewBox")
    unnamed = render_mermaid(browser_session, graph, font_files=[font])
    assert [warning.code for warning in unnamed.warnings] == ["mermaid/font-unused"]
    assert "@font-face" not in unnamed.svg

    with browser_session.page({"/": '<!doctype html><meta charset="utf-8">'}) as page:
        assert page.evaluate(
            """async svg => {
                const parsed = new DOMParser().parseFromString(svg, 'image/svg+xml');
                document.body.append(parsed.documentElement);
                const label = document.querySelector('.nodeLabel');
                const range = new Range();
                range.selectNodeContents(label);
                await document.fonts.ready;
                return {
                    faces: [...document.fonts].map(face => face.status),
                    widthInEms: range.getBoundingClientRect().width /
                                parseFloat(getComputedStyle(label).fontSize),
                };
            }""",
            first.svg,
        ) == {"faces": ["loaded"], "widthInEms": 26}


def test_font_gone_after_parsing_is_a_diagnostic(tmp_path: Path) -> None:
    missing = tmp_path / "missing.ttf"
    with BrowserSession() as session, pytest.raises(DiagramError) as caught:
        render_mermaid(session, "flowchart LR\n a --> b", font_files=[missing])
    [diagnostic] = caught.value.diagnostics
    assert diagnostic.code == "mermaid/font-unreadable"


@pytest.mark.browser
def test_font_bytes_are_snapshotted_before_layout(
    browser_session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    font = _font(tmp_path / "regular.ttf")
    replacement = _font(tmp_path / "replacement.ttf", "Replacement").read_bytes()
    graph = "flowchart LR\n a[abcdefghijklmnopqrstuvwxyz] --> b[label]"
    config = {"fontFamily": '"Test & Face"'}
    first = render_mermaid(browser_session, graph, config=config, font_files=[font])
    kept_page = browser_session.kept_page

    @contextmanager
    def replace_font(files, *, script):
        font.write_bytes(replacement)
        with kept_page(files, script=script) as page:
            yield page

    monkeypatch.setattr(browser_session, "kept_page", replace_font)
    assert render_mermaid(browser_session, graph, config=config, font_files=[font]) == first


@pytest.mark.browser
def test_unused_italic_is_not_embedded(browser_session, tmp_path: Path) -> None:
    regular = _font(tmp_path / "regular.ttf")
    italic = _font(tmp_path / "italic.ttf", italic=True)
    graph = "flowchart LR\n a[abcdefghijklmnopqrstuvwxyz] --> b[label]"
    config = {"fontFamily": '"Test & Face"'}
    first = render_mermaid(browser_session, graph, config=config, font_files=[regular])
    both = render_mermaid(browser_session, graph, config=config, font_files=[regular, italic])
    assert both.svg == first.svg
    [diagnostic] = both.warnings
    assert diagnostic.code == "mermaid/font-unused"
    assert "italic.ttf" in diagnostic.message

    styled = {**config, "themeCSS": ".nodeLabel { font-style: italic; }"}
    result = render_mermaid(browser_session, graph, config=styled, font_files=[regular, italic])
    assert ";font-style:italic;unicode-range:" in result.svg


@pytest.mark.browser
def test_pinned_pack_is_read_from_its_own_cache_file(
    browser_session, icons, tmp_path: Path
) -> None:
    pinned = {
        "prefix": "test",
        "width": 24,
        "height": 24,
        "lastModified": 1600000000,
        "icons": {"retired": {"body": '<path d="M1 1h2v2H1z"/>'}},
    }
    (tmp_path / "icons" / "test@1.2.3.json").write_text(json.dumps(pinned))
    source = 'flowchart TB\n a@{ icon: "test:retired", label: "Old" }'
    result = render_mermaid(browser_session, source, icon_packs={"test": "test@1.2.3"})
    assert "M1 1h2v2H1z" in result.svg
    assert result.icon_packs == {"test@1.2.3": 1600000000}


def test_receipt_separates_a_pack_from_its_pin() -> None:
    result = Result(Path("a.mmd"), Engine.MERMAID, (), (), {"mdi@1.2.3": 5, "logos": None})
    assert result.to_json()["icon_packs"] == [
        {"prefix": "logos", "version": None, "last_modified": None},
        {"prefix": "mdi", "version": "1.2.3", "last_modified": 5},
    ]


# One small diagram of every type the bundled Mermaid detects.
EVERY_TYPE = {
    "flowchart": "flowchart TB\n a --> b\n b --> c",
    "sequence": "sequenceDiagram\n Alice->>Bob: hi\n Bob-->>Alice: yo",
    "class": "classDiagram\n Animal <|-- Duck",
    "state": "stateDiagram-v2\n [*] --> Idle\n Idle --> Busy\n Busy --> [*]",
    "er": "erDiagram\n CUSTOMER ||--o{ ORDER : places",
    "journey": "journey\n title Day\n section Work\n  Code: 5: Me",
    "gantt": "gantt\n dateFormat YYYY-MM-DD\n todayMarker off\n Task :a1, 2024-01-01, 3d",
    "pie": 'pie\n "Dogs" : 3\n "Cats" : 1',
    "quadrant": "quadrantChart\n x-axis Low --> High\n y-axis Low --> High\n A: [0.3, 0.6]",
    "requirement": (
        "requirementDiagram\n requirement r1 {\n id: 1\n text: must\n risk: high\n"
        " verifymethod: test\n }\n element e1 {\n type: sim\n }\n e1 - satisfies -> r1"
    ),
    "gitGraph": "gitGraph\n commit\n branch develop\n commit\n checkout main\n merge develop",
    "c4": 'C4Context\n Person(a, "User")\n System(b, "System")\n Rel(a, b, "Uses")',
    "mindmap": "mindmap\n root((Root))\n  A\n  B",
    "timeline": "timeline\n title History\n 2020 : A\n 2021 : B",
    "sankey": "sankey-beta\nA,B,10\nA,C,5",
    "xychart": 'xychart-beta\n x-axis [a, b, c]\n y-axis "v" 0 --> 10\n bar [1, 5, 9]',
    "block": "block-beta\n columns 2\n a b\n a --> b",
    "packet": 'packet-beta\n 0-15: "Source"\n 16-31: "Destination"',
    "kanban": "kanban\n todo[Todo]\n  t1[Task]\n done[Done]\n  t2[Other]",
    "architecture": (
        "architecture-beta\n group api(cloud)[API]\n service db(database)[Database] in api\n"
        " service server(server)[Server] in api\n db:L -- R:server"
    ),
    "radar": 'radar-beta\n axis a["A"], b["B"], c["C"]\n curve x["X"]{1, 2, 3}',
    "treemap": 'treemap-beta\n"Root"\n    "A": 10\n    "B": 20',
    "info": "info",
    "ishikawa": "ishikawa-beta\n    Late\n    Process\n        Queue\n    People\n        Training",
    "usecase": 'usecase-beta\nactor User("User")\nLogin("Log in")\nUser --> Login',
    "eventmodeling": (
        "eventmodeling\n\ntf 01 ui ShopUI\ntf 02 cmd AddItem\ntf 03 evt ItemAdded\n"
        "tf 04 rmo CartView ->> 03"
    ),
    "venn": 'venn-beta\n set A\n set B\n union A,B["Both"]',
    "treeView": (
        'treeView-beta\n    "Drive"\n        "Reports"\n            "Q1.pdf"\n        "Notes"'
    ),
    "wardley": (
        "wardley-beta\ntitle Tea\nanchor Business [0.95, 0.63]\ncomponent Cup [0.73, 0.78]\n"
        "component Kettle [0.43, 0.35]\nBusiness -> Cup\nCup -> Kettle\nevolve Kettle 0.62"
    ),
    "cynefin": (
        'cynefin-beta\n title Incidents\n complex\n  "Investigate"\n clear\n  "Restart"\n'
        ' complex --> clear : "Known"'
    ),
    "railroad": 'railroad-beta\n digit = choice(terminal("0"), terminal("1")) ;',
    "railroad-ebnf": 'railroad-ebnf-beta\n number = digit+ ;\n digit = "0" | "1" ;',
    "railroad-abnf": "railroad-abnf-beta\n label = 1*( ALPHA / DIGIT ) ;",
    "railroad-peg": 'railroad-peg-beta\n Number <- Digit+ ;\n Digit <- "0" / "1" ;',
    "swimlane": (
        "swimlane-beta LR\n subgraph Customer\n  request[Request]\n end\n subgraph Support\n"
        "  answer[Answer]\n end\n request --> answer"
    ),
    "agentflow": (
        'agentflow-beta TB\n flow reviewer["Review"]\n  changes["Gather"]@{ shape: input }\n'
        '  analyse["Analyse"]@{ shape: task }\n  changes --> analyse\n end'
    ),
}


@pytest.mark.browser
def test_render_is_the_same_whatever_rendered_before(
    browser_session, icons, tmp_path: Path
) -> None:
    pinned = {"prefix": "test", "icons": {"account": {"body": '<path d="M1 1h2v2H1z"/>'}}}
    (tmp_path / "icons" / "test@1.2.3.json").write_text(json.dumps(pinned))
    graph = "flowchart TB\n a --> b"
    icon = 'flowchart TB\n a@{ icon: "test:account", label: "A" }'
    shared = {"theme": "forest", "layout": "elk", "themeCSS": ".node rect { stroke-width: 7px; }"}
    face = {"fontFamily": '"Test & Face"', "themeVariables": {"fontFamily": '"Test & Face"'}}
    renders: dict[str, tuple[str, dict]] = {
        **{name: (source, {}) for name, source in EVERY_TYPE.items()},
        "dark theme": (graph, {"theme": "dark"}),
        "plain": (graph, {}),
        "shared config": (graph, {"config": shared}),
        "frontmatter": ("---\nconfig:\n  theme: neutral\n  look: handDrawn\n---\n" + graph, {}),
        "icon": (icon, {}),
        "same icon from a pinned pack": (icon, {"icon_packs": {"test": "test@1.2.3"}}),
        "preset": (graph, {"preset": "archify"}),
        "legend": ("flowchart TB\n %% legend: app Service\n a --> b\n class a app", {}),
        "font": (graph, {"font_files": [_font(tmp_path / "test.ttf")], "config": face}),
    }

    def sweep(names) -> dict[str, str]:
        return {
            name: render_mermaid(browser_session, renders[name][0], **renders[name][1]).svg
            for name in names
        }

    first = sweep(renders)
    second = sweep(reversed(renders))
    assert [name for name in renders if first[name] != second[name]] == []


@pytest.mark.browser
def test_page_blocks_unlisted_and_external_requests(browser_session) -> None:
    with browser_session.page({"/": "<html></html>", "/ok.json": '{"ok":true}'}) as page:
        result = page.evaluate("""async () => {
          const read = async url => {
            try {return await (await fetch(url)).json()} catch {return 'blocked'}
          };
          return await Promise.all(['/ok.json','/missing.json','https://example.com/leak'].map(read));
        }""")
        assert result == [{"ok": True}, "blocked", "blocked"]


@pytest.mark.browser
@pytest.mark.parametrize("suffix,source", [(".d2", "a -> b"), (".mmd", "flowchart TB\n a --> b")])
def test_pipeline_converts_each_format(
    browser_session, tmp_path: Path, suffix: str, source: str
) -> None:
    path = tmp_path / f"diagram{suffix}"
    path.write_text(source)
    targets = {fmt: tmp_path / f"diagram.{fmt}" for fmt in ("svg", "png", "pdf", "html")}
    result = render_source(Source(path), targets, RenderOptions(), browser_session)
    assert result.ok, result.diagnostics
    assert svg_size(targets["svg"].read_text())[0] > 0
    assert targets["png"].read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert targets["pdf"].read_bytes().startswith(b"%PDF-")
    assert "<!doctype html>" in targets["html"].read_text()


@pytest.mark.browser
def test_frontmatter_theme_wins_without_inheriting_cli_palette(browser_session, icons) -> None:
    source = (
        "---\nconfig:\n  theme: base\n---\nflowchart TB\n"
        ' a@{ icon: "test:account", form: "rounded", label: "Customer" } --> b'
    )
    light = render_mermaid(browser_session, source).svg
    assert render_mermaid(browser_session, source, theme="dark").svg == light


@pytest.mark.browser
def test_text_over_mermaid_limit_is_refused(browser_session) -> None:
    line = "  Alice->>Bob: " + "payload " * 10 + "\n"
    under = "sequenceDiagram\n" + line * 520  # 49936 characters
    assert render_mermaid(browser_session, under).svg
    with pytest.raises(DiagramError) as caught:
        render_mermaid(browser_session, under + line)
    [diagnostic] = caught.value.diagnostics
    assert diagnostic.code == "mermaid/too-large"
    assert "50032" in diagnostic.message
    assert "50000" in diagnostic.message


@pytest.mark.browser
def test_only_a_bundled_theme_renders(browser_session) -> None:
    graph = "flowchart TB\n a --> b"
    assert render_mermaid(browser_session, graph, theme="forest").svg
    for source, theme in [(graph, "nope"), ("---\nconfig:\n  theme: nope\n---\n" + graph, None)]:
        with pytest.raises(DiagramError) as caught:
            render_mermaid(browser_session, source, theme=theme)
        [diagnostic] = caught.value.diagnostics
        assert (diagnostic.code, diagnostic.severity) == ("mermaid/theme-unknown", "error")
        assert "'nope'" in diagnostic.message
        assert "forest" in diagnostic.hint


@pytest.mark.browser
def test_git_graph_renders_the_same_every_time(browser_session) -> None:
    source = "gitGraph\n commit\n commit\n branch develop\n commit\n checkout main\n merge develop"
    first = render_mermaid(browser_session, source).svg
    assert render_mermaid(browser_session, source).svg == first


@pytest.mark.browser
def test_render_past_the_deadline_times_out_and_the_session_recovers(
    browser_session, monkeypatch: pytest.MonkeyPatch
) -> None:
    graph = "flowchart TB\n a --> b"
    monkeypatch.setattr("mermaid_arch.mermaid.MERMAID_TIMEOUT_SECONDS", 0.001)
    with pytest.raises(DiagramError) as caught:
        render_mermaid(browser_session, graph)
    assert [d.code for d in caught.value.diagnostics] == ["mermaid/timeout"]
    monkeypatch.undo()
    assert render_mermaid(browser_session, graph).svg


@pytest.mark.browser
def test_fonts_name_what_drew_the_labels(browser_session) -> None:
    result = render_mermaid(browser_session, "flowchart TB\n a[Start] --> b[Stop]")
    assert isinstance(result.fonts, tuple)
    assert result.fonts
    assert all(isinstance(font, str) and font for font in result.fonts)
    assert list(result.fonts) == sorted(set(result.fonts))
    assert "data-mermaid-arch-font" not in result.svg
