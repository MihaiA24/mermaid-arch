"""Pele, the default renderer of Mermaid sources: Mermaid syntax, Pele's own layout and look."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from mermaid_arch.browser import BrowserSession
from mermaid_arch.mermaid import (
    _DIRECTIVE,
    _FONT_TAG,
    _FRONTMATTER,
    _JS_HELPERS,
    _PRESETS,
    MERMAID_TIMEOUT_SECONDS,
    _assets,
    _finish_svg,
    _fonts,
    _icon_references,
    _legend,
    _unused_roles,
    load_preset,
    merge_config,
)
from mermaid_arch.models import Diagnostic, DiagramError, SvgResult, error, warning

PELE_VERSION = "1.13.0"
# The Mermaid renderers a source can pick with `%% renderer:`; the first is the default.
RENDERERS = ("pele", "mermaid")
_RENDERER = re.compile(r"^[ \t]*%%[ \t]*renderer:(.*)$", re.M)
# Source config keys only Mermaid reads. Pele takes its font from the --config file alone.
_FONT = frozenset({"fontFamily", "fontSize"})
_MERMAID_ONLY = frozenset({"layout", "look", "theme", "themeCSS"}) | _FONT
# shortcut: patterns, not a YAML or JSON parser; block scalars and multi-line strings can
# mislead the scan. Parse the config with line marks if that bites.
# A key: a word, maybe quoted, before a colon. A mapping value is a flow mapping, or the block
# of lines below indented deeper.
_KEY = re.compile(r"""(?:^|[\s{,"'])(\w+)["']?\s*:""", re.M)
_BLOCK_KEY = re.compile(r"""[ \t]*["']?(\w+)["']?[ \t]*:""")
_FLOW = re.compile(r"\s*\{")
_NESTING = {"{": 1, "[": 1, "}": -1, "]": -1}
# One-line quoted strings and YAML comments, leftmost first, so a `#` in a string is text. A
# quoted string not followed by `:` is a value, and words inside it are text.
_TEXT = re.compile(r""""(?:[^"\\\n]|\\.)*"|'(?:[^'\n]|'')*'|(?<!\S)#[^\n]*""")
_COLON = re.compile(r"\s*:")
# The themeVariables Pele reads: its chart palettes from any config, the font from --config.
_PALETTE = re.compile(r"pie[1-8]|git[0-7]|cScale[0-8]|venn[1-8]|xyChart\.plotColorPalette")
_PIXELS = re.compile(r"\s*(\d+(?:\.\d+)?)(?:px)?\s*")
_COMMENT = re.compile(r"/\*.*?\*/\s*", re.S)
# The viewer's dark variant: Pele's dark palette on the viewer's dark canvas.
_DARK = (
    "--pele-bg:#1e1e2e;--pele-fg:#cecdc3;--pele-muted:#878580;--pele-line:#cecdc3;"
    "--pele-surface:#1c1b1a;--pele-surface-alt:#282726;--pele-border:#403e3c;"
    "--pele-accent:#4385be;--pele-critical:#d14d41"
)
_RENDER = (
    r"""args => {
  // Start the render after this call returns, so that Python can wait for it with a deadline
  // that holds even while a layout never yields the main thread.
  setTimeout(async () => { window.mermaidArchResult = await render(args); }, 0);

  async function render({source, id, options, markup, monochrome, presetCSS, fontTag, legend}) {
    try {
      seedRandom();
      // Pele measures labels as it lays them out: --font faces must be loaded before that.
      await Promise.all([...document.fonts].map(face => face.load()));
      const icons = name => Object.hasOwn(markup, name) ? markup[name] : null;
      let svg;
      try {
        ({svg} = pele.render(source, {...options, icons}));
      } catch (e) {
        const line = e.line ?? 0;
        return {ok: false, code: e.code ?? null, message: String(e.message || e), line};
      }
      const container = document.getElementById('container');
      container.innerHTML = svg;
      const root = container.querySelector(':scope > svg');
      root.id = id;
      // Pele applies a classDef to a named edge but leaves the class name off its group; with
      // the name there, shared CSS can colour edges by role.
      const model = pele.parse(source, {config: options.config});
      for (const edge of Array.isArray(model?.edges) ? model.edges : []) {
        if (!edge.id || !edge.classes?.length) continue;
        root.querySelector(`g.pele-edge[data-id="${CSS.escape(edge.id)}"]`)
          ?.classList.add(...edge.classes);
      }
      // Each use inlines the icon's artwork again: give every copy's ids a diagram-scoped name,
      // so neither two uses nor two inlined diagrams share a gradient or clip path.
      let count = 0;
      for (const icon of root.querySelectorAll('svg.pele-icon')) {
        // Pele draws a single-colour icon in the diagram's text colour; as documented, it follows
        // the colour its label is given.
        const fill = icon.parentElement.querySelector(':scope > text.pele-label')?.style.fill;
        if (fill) icon.style.color = fill;
        const ids = new Map([...icon.querySelectorAll('[id]')]
          .map(element => [element.id, `${id}_iconify-${count++}`]));
        const rename = key => ids.get(key) ?? key;
        for (const element of ids.size ? icon.querySelectorAll('*') : []) {
          for (const attribute of [...element.attributes]) {
            let value = attribute.value.replace(/url\(\s*(["']?)#([^"')\s]+)\1\s*\)/gi,
              (_, quote, key) => `url(${quote}#${rename(key)}${quote})`);
            if (attribute.name === 'id') value = rename(value);
            else if (attribute.localName === 'href' && value.startsWith('#')) {
              value = '#' + rename(value.slice(1));
            }
            if (value !== attribute.value) attribute.value = value;
          }
        }
      }
      if (monochrome) {
        for (const shape of root.querySelectorAll('svg.pele-icon svg *')) {
          for (const name of ['fill', 'stroke']) {
            if (![null, 'none'].includes(shape.getAttribute(name))) {
              shape.setAttribute(name, 'currentColor');
            }
            if (!['', 'none'].includes(shape.style.getPropertyValue(name))) {
              shape.style.setProperty(name, 'currentColor');
            }
          }
        }
      }
      const round = value => Math.round(value * 1000) / 1000;
      if (presetCSS !== null) {
        const style = document.createElementNS(root.namespaceURI, 'style');
        style.textContent = presetCSS;
        root.prepend(style);
        // Brand logos keep their own colours; a chip behind each keeps dark ones legible on a
        // dark canvas.
        for (const icon of root.querySelectorAll('svg.pele-icon:has(> svg.iconify-brand)')) {
          const [x, y, w, h] = ['x', 'y', 'width', 'height'].map(name => icon[name].baseVal.value);
          icon.insertAdjacentHTML('beforebegin', `<rect class="icon-chip" x="${round(x - 2)}" `
            + `y="${round(y - 2)}" width="${round(w + 4)}" height="${round(h + 4)}" rx="3"/>`);
        }
      }
      await document.fonts.ready;
      const unusedRoles = legend ? addLegend(root, legend) : [];
      if (presetCSS !== null) {
        // The preset's dotted canvas, sized to the final viewBox, under everything drawn.
        const {x, y, width, height} = root.viewBox.baseVal;
        const box = `x="${round(x)}" y="${round(y)}" width="${round(width)}" `
          + `height="${round(height)}"`;
        root.querySelector(':scope > style').insertAdjacentHTML('afterend',
          `<defs><pattern id="${id}-canvas-dots" width="24" height="24" `
          + 'patternUnits="userSpaceOnUse"><circle cx="12" cy="12" r=".85" '
          + 'style="fill:var(--dot,#e2e8f0)"/></pattern></defs>'
          + '<g class="pele-canvas" aria-hidden="true" pointer-events="none">'
          + `<rect ${box} style="fill:var(--bg,#f8fafc)"/>`
          + `<rect ${box} fill="url(#${id}-canvas-dots)"/></g>`);
      }
      pruneStyles(root);
      roundNumbers(root);
      return {ok: true, unusedRoles, ...(await finish(root, fontTag))};
    } catch (e) {
      return {ok: false, code: null, message: String(e.message || e), line: 0};
    }
  }
"""
    + _JS_HELPERS
    + "}"
)


def renderer_for(source: str, default: str) -> str:
    """The renderer `source`'s `%% renderer:` directive names, else `default`."""
    frontmatter = _FRONTMATTER.match(source)
    directives = _RENDERER.finditer(source, frontmatter.end() if frontmatter else 0)
    found = next(directives, None)
    if found is None:
        return default
    line = source.count("\n", 0, found.start()) + 1
    if duplicate := next(directives, None):
        raise DiagramError(
            error(
                "mermaid/renderer",
                "second `%% renderer:` directive",
                line=source.count("\n", 0, duplicate.start()) + 1,
                hint="keep one `%% renderer:` directive",
            )
        )
    name = found[1].strip()
    if name not in RENDERERS:
        raise DiagramError(
            error(
                "mermaid/renderer",
                f"unknown renderer {name!r}",
                line=line,
                hint="write `%% renderer: " + "` or `%% renderer: ".join(RENDERERS) + "`",
            )
        )
    return name


def pele_dark(svg: str, svg_id: str) -> str:
    """`svg`, rendered by Pele without a preset, in Pele's dark palette."""
    # The root element is the first line.
    head, _, rest = svg.partition("\n")
    return f"{head}\n<style>#{svg_id}{{{_DARK}}}</style>\n{rest}"


def render_pele(
    session: BrowserSession,
    source: str,
    *,
    config: Mapping[str, object] | None = None,
    icon_packs: Mapping[str, str] | None = None,
    svg_id: str = "mermaid-arch",
    preset: str | None = None,
    monochrome_icons: bool = False,
    font_files: Sequence[Path] = (),
) -> SvgResult:
    """Render `source` with Pele; the arguments mean what they mean for `render_mermaid`.

    Pele reads the config's font, font size, chart palettes and diagram settings such as
    `flowchart`; it ignores themes, looks, layouts, themeCSS and the other themeVariables.
    Frontmatter config replaces `config`'s top-level keys whole, where Mermaid merges them key
    by key.
    """
    base = load_preset(preset) if preset else {}
    site = merge_config(base, config or {})
    legend, legend_line = _legend(source)
    references = _icon_references(source)
    packs, routes, faces, modified = _assets(references, icon_packs, font_files)
    markup: dict[str, str] = {}
    for name, uses in references.items():
        for written, icon, line in uses:
            if written in markup:
                continue
            try:
                markup[written] = _icon_markup(packs[name], icon, brand=not monochrome_icons)
            except (ValueError, OverflowError) as exc:
                raise DiagramError(
                    error(
                        "mermaid/icon-invalid",
                        f"icon {written} has invalid metadata: {exc}",
                        line=line,
                        hint="repair the cached Iconify pack, or choose another icon",
                    )
                ) from None
    try:
        with session.kept_page(routes, script=_bundle()) as page:
            page.evaluate(
                _RENDER,
                {
                    "source": source,
                    "id": svg_id,
                    "options": _options(site, (config or {}, base), svg_id),
                    "markup": markup,
                    "monochrome": monochrome_icons,
                    "presetCSS": (
                        _COMMENT.sub(
                            "", (_PRESETS / f"{preset}.pele.css").read_text("utf-8")
                        ).replace(":root", f"#{svg_id}")
                        if preset
                        else None
                    ),
                    "fontTag": _FONT_TAG,
                    "legend": legend,
                },
            )
            result = page.wait_for_function(
                "() => window.mermaidArchResult", timeout=MERMAID_TIMEOUT_SECONDS * 1000
            ).json_value()
            fonts, drawn_text = (
                _fonts(page, capture_text=result["transformed"]) if result["ok"] else ((), "")
            )
    except PlaywrightTimeoutError:
        raise DiagramError(
            error(
                "mermaid/timeout",
                f"Pele did not finish within {MERMAID_TIMEOUT_SECONDS} s",
                hint="split the diagram into an overview plus drill-down diagrams",
            )
        ) from None
    except PlaywrightError as exc:
        raise DiagramError(error("mermaid/render", str(exc))) from None
    if not result["ok"]:
        raise DiagramError(_failure(result))
    diagnostics = _ignored(source, config)
    diagnostics += _unused_roles(result["unusedRoles"], legend_line)
    svg = _finish_svg(result, faces, drawn_text, diagnostics)
    return SvgResult(svg, tuple(diagnostics), modified, fonts)


def _options(
    site: Mapping[str, Any], layers: Sequence[Mapping[str, Any]], svg_id: str
) -> dict[str, object]:
    """Pele's render options from Mermaid config: it lays text out in the options' font only.

    `layers` are the configs `site` merges, highest first: a font setting in one beats those
    below it, and within one, themeVariables beat the top level.
    """
    flowchart = site.get("flowchart")
    flowchart = flowchart if isinstance(flowchart, Mapping) else {}
    options: dict[str, object] = {
        "config": site,
        "idPrefix": svg_id,
        "responsive": False,
        "autoDirection": False,
    }
    scopes = [
        scope
        for layer in layers
        for scope in (layer.get("themeVariables"), layer)
        if isinstance(scope, Mapping)
    ]
    families = (scope.get("fontFamily") for scope in scopes)
    if (family := next((f for f in families if isinstance(f, str)), None)) is not None:
        options["fontFamily"] = family
    sizes = (_pixels(scope.get("fontSize")) for scope in scopes)
    if (size := next((s for s in sizes if s is not None), None)) is not None:
        options["fontSize"] = size
    if isinstance(padding := flowchart.get("diagramPadding"), int | float):
        options["padding"] = padding
    return options


def _pixels(size: object) -> float | None:
    """A positive font size, given as a number or in CSS pixels; None for anything else."""
    if isinstance(size, str) and (parsed := _PIXELS.fullmatch(size)):
        size = float(parsed[1])
    if isinstance(size, int | float) and not isinstance(size, bool) and 0 < size < math.inf:
        return size
    return None


def _icon_markup(pack: Mapping[str, Any], icon: str, *, brand: bool) -> str:
    """Icon `icon` of Iconify pack `pack` as an SVG element, as Iconify builds it.

    Aliases resolve to their parent, adding their flips and rotation; loading checked that
    `icon` resolves to artwork. `brand` marks artwork with colours of its own, as opposed to
    artwork drawn in `currentColor`.
    """
    icons, aliases = pack["icons"], pack.get("aliases", {})
    chain: list[Mapping[str, Any]] = []
    while icon not in icons:
        chain.append(aliases[icon])
        icon = aliases[icon]["parent"]
    chain += [icons[icon], pack]

    def coordinate(key: str, default: float) -> float:
        value = next((item[key] for item in chain if key in item), default)
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{key} must be a finite number")
        return value

    left, top = coordinate("left", 0), coordinate("top", 0)
    width, height = coordinate("width", 16), coordinate("height", 16)
    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive")
    h_flip = v_flip = False
    rotate = 0
    for item in chain:
        h, v = item.get("hFlip", False), item.get("vFlip", False)
        turn = item.get("rotate", 0)
        if not isinstance(h, bool) or not isinstance(v, bool):
            raise ValueError("hFlip and vFlip must be booleans")
        if type(turn) is not int:
            raise ValueError("rotate must be an integer")
        h_flip ^= h
        v_flip ^= v
        rotate += turn
    # Iconify's iconToSVG: a flip moves the box to the origin; rotation turns about its centre.
    transforms: list[str] = []
    if h_flip and v_flip:
        rotate += 2
    elif h_flip:
        transforms += [f"translate({_number(width + left)} {_number(-top)})", "scale(-1 1)"]
        left = top = 0
    elif v_flip:
        transforms += [f"translate({_number(-left)} {_number(height + top)})", "scale(1 -1)"]
        left = top = 0
    rotate %= 4
    if rotate == 1:
        centre = _number(height / 2 + top)
        transforms.insert(0, f"rotate(90 {centre} {centre})")
    elif rotate == 2:
        transforms.insert(0, f"rotate(180 {_number(width / 2 + left)} {_number(height / 2 + top)})")
    elif rotate == 3:
        centre = _number(width / 2 + left)
        transforms.insert(0, f"rotate(-90 {centre} {centre})")
    if rotate % 2:
        left, top, width, height = top, left, height, width
    body = chain[-2]["body"]
    if transforms:
        body = f'<g transform="{" ".join(transforms)}">{body}</g>'
    marked = ' class="iconify-brand"' if brand and "currentColor" not in body else ""
    box = " ".join(_number(value) for value in (left, top, width, height))
    return (
        f'<svg{marked} viewBox="{box}" width="24" height="24" fill="currentColor" stroke="none" '
        f'stroke-width="1" stroke-linecap="butt" stroke-linejoin="miter">{body}</svg>'
    )


def _number(value: float) -> str:
    return f"{value:g}"


def _failure(result: Mapping[str, Any]) -> Diagnostic:
    code, message, line = result["code"], result["message"], result["line"] or None
    if code in ("syntax", "semantic"):
        return error(
            "mermaid/parse",
            message,
            line=line,
            hint="repair the syntax at this source line; the excerpt marks the token",
        )
    if code == "limit":
        return error(
            "mermaid/too-large",
            f"Pele cannot draw this source: {message}",
            line=line,
            hint="split it into an overview plus drill-down diagrams, or add "
            "`%% renderer: mermaid` to render it with Mermaid",
        )
    if code == "unsupported-diagram":
        return error(
            "mermaid/renderer-unsupported",
            f"Pele cannot draw this source: {message}",
            hint="add `%% renderer: mermaid` to render it with Mermaid",
        )
    return error("mermaid/render", message, line=line)


def _blank(text: re.Match[str]) -> str:
    """A quoted key as written; spaces for a comment or a quoted value, whose words are text."""
    if text[0][0] != "#" and _COLON.match(text.string, text.end()):
        return text[0]
    return " " * len(text[0])


def _children(text: str, start: int) -> tuple[list[tuple[str, int]], int]:
    """The keys of the mapping valued at the key ending at `start`, and where that value ends.

    Each key comes with the offset after it; keys nested deeper are left out.
    """
    children: list[tuple[str, int]] = []
    if flow := _FLOW.match(text, start):
        end, depth = flow.end(), 1
        while depth and end < len(text):
            depth += _NESTING.get(text[end], 0)
            end += 1
        depth, scanned = 0, flow.end()
        for key in _KEY.finditer(text, flow.end() - 1, end):
            depth += sum(_NESTING.get(c, 0) for c in text[scanned : key.start(1)])
            scanned = key.start(1)
            if depth == 0:
                children.append((key[1], key.end()))
        return children, end
    stop = text.find("\n", start)
    if stop < 0 or any(token[0] not in "&!" for token in text[start:stop].split()):
        return children, start  # a scalar; only an anchor or a tag may precede a block mapping
    head = text[text.rfind("\n", 0, start) + 1 : start]
    indent, inner = len(head) - len(head.lstrip(" \t")), None
    at = stop + 1
    while at < len(text):
        stop = text.find("\n", at)
        stop = len(text) if stop < 0 else stop
        row = text[at:stop]
        if content := row.lstrip(" \t"):
            depth = len(row) - len(content)
            if depth <= indent:
                break
            inner = inner or depth
            if depth == inner and (key := _BLOCK_KEY.match(text, at)):
                children.append((key[1], key.end()))
        at = stop + 1
    return children, at


def _line(source: str, offset: int) -> int:
    return source.count("\n", 0, offset) + 1


def _ignored(source: str, config: Mapping[str, object] | None) -> list[Diagnostic]:
    """Warnings for the Mermaid-only settings in the source's config and the --config file.

    Each line of the source that sets one is reported, so every line to change is named.
    """
    found: list[tuple[str, str, int]] = []
    for block in (*_FRONTMATTER.finditer(source), *_DIRECTIVE.finditer(source)):
        text = _TEXT.sub(_blank, block[0])
        end = 0
        for key in _KEY.finditer(text):
            if key.start(1) < end:
                continue  # a key of the themeVariables just scanned
            if key[1] in _MERMAID_ONLY:
                found.append((key[1], key[1], _line(source, block.start() + key.end())))
            elif key[1] == "themeVariables":
                children, end = _children(text, key.end())
                for name, at in children:
                    paths = (
                        [(f"{name}.{inner}", a) for inner, a in _children(text, at)[0]]
                        if name == "xyChart"
                        else [(name, at)]
                    )
                    found += [
                        (f"themeVariables.{path}", path, _line(source, block.start() + a))
                        for path, a in paths
                        if not _PALETTE.fullmatch(path)
                    ]
    ignored = [
        warning(
            "mermaid/option-ignored",
            f"{key} is a Mermaid setting; Pele, the default renderer, draws without it",
            line=line,
            hint="add `%% renderer: mermaid` to render this source with Mermaid"
            + (f", or set {name} in the --config file" if name in _FONT else ""),
        )
        for key, name, line in found
    ]
    hint = "add `%% renderer: mermaid` to the sources that need it, or pass --renderer mermaid"
    if config is None:
        return ignored
    ignored += [
        warning(
            "mermaid/option-ignored",
            f"{key} in the --config file is a Mermaid setting; Pele draws without it",
            hint=hint,
        )
        for key in ("layout", "look", "theme", "themeCSS")
        if key in config
    ]
    variables = config.get("themeVariables")
    variables = variables if isinstance(variables, Mapping) else {}
    chart = variables.get("xyChart")
    paths = [key for key in variables if key != "xyChart"]
    paths += [f"xyChart.{key}" for key in chart] if isinstance(chart, Mapping) else []
    unread = sorted(path for path in paths if path not in _FONT and not _PALETTE.fullmatch(path))
    if unread:
        ignored.append(
            warning(
                "mermaid/option-ignored",
                f"themeVariables {', '.join(unread)} in the --config file are Mermaid settings; "
                "Pele reads only fontFamily, fontSize and the chart palettes: pie1-8, git0-7, "
                "cScale0-8, venn1-8 and xyChart.plotColorPalette",
                hint=hint,
            )
        )
    return ignored


@cache
def _bundle() -> str:
    return (files("mermaid_arch") / "assets" / "pele.global.js").read_text(encoding="utf-8")
