# Mermaid authoring

- **Repository source.** Use `.mmd` or `.mermaid`, or a fenced `mermaid` block in the Markdown
  file it illustrates; export the SVG for Markdown hosts that do not support the exact Mermaid
  version or icon syntax.
- **Renderer.** Pele 1.13.0, the default, reads Mermaid syntax and draws it with its own layout
  and look; the tool also bundles Mermaid 12.3.0. A `%% renderer: mermaid` line renders one
  source with Mermaid, `--renderer mermaid` every source; the line wins over the flag. Only
  Mermaid reads `theme`, `look`, `layout`, `themeCSS` and most `themeVariables`. Pele reads the
  chart palettes (`pie1`–`pie8`, `git0`–`git7`, `cScale0`–`cScale8`, `venn1`–`venn8`,
  `xyChart.plotColorPalette`) and takes `fontFamily` and `fontSize` from the `--config` file
  alone: under Pele each line that sets another is reported as `mermaid/option-ignored`. A
  source Pele cannot draw, such as ZenUML, fails as `mermaid/renderer-unsupported`. Both hints
  name `%% renderer: mermaid`.
- **Source configuration.** Put spacing in YAML frontmatter `config`, and under Mermaid the
  theme and `themeCSS` too. Under Pele, a frontmatter block such as `flowchart:` replaces the
  same block of the `--config` file whole. Under Mermaid, a source that pins `theme` overrides
  the CLI theme and produces a single-variant HTML viewer; its paper remains light while viewer
  chrome can switch themes. Leave the theme unpinned for separate light and dark variants; Pele
  sources get both, except under `--preset archify`, whose dark mode follows the reader's
  colour scheme. A theme name outside the bundled set fails as `mermaid/theme-unknown`; its
  hint lists the set.
- **Shared look.** Several diagrams with one look keep theme, spacing and role CSS in one
  Mermaid config JSON passed as `--config FILE`; each source then carries only `class id role`.
  Frontmatter overrides the file per key, and a `theme` in the file pins the theme as
  frontmatter does. `--preset archify` is a built-in look: a dotted canvas, a monospace font
  stack, colour per role (`actor`, `app`, `sec`, `data`, `ext`, `danger`) and a status (`new`,
  `later`, `planned`) that replaces the role colour with its own and dashes the border. A node
  takes a role or status with `class id role`, a named edge with `class edgeId role`. Sequence
  diagrams omit the bottom participant copies (`sequence.mirrorActors: false`) because they
  have no IDs for role styling. Dark mode follows the reader's colour scheme, not `--theme`,
  `--dark-theme` or the HTML viewer's theme button. `--config` and frontmatter override the
  preset per key; under Mermaid their `themeCSS` adds to its. A `classDef` or `style` colour
  on a node or subgraph wins over its role. Record the full render command, flags included, in
  each source's `%% Render:` comment.
- **themeCSS** (Mermaid only). `:root` addresses the SVG itself: declare CSS variables and the
  canvas `background` there; Mermaid nests every other selector under it. In frontmatter use
  descendant selectors: Mermaid discards a frontmatter string containing `<`, `>` or
  `url(data:`, reported as `mermaid/theme-css-dropped`; the `--config` file accepts `>`. For
  one SVG that follows the reader's theme, override the variables in a dark media query; PNG
  and PDF capture the light rules.

  ```css
  :root { --app: #2563eb; --app-fill: #eff6ff; background: #f8fafc; }
  @media (prefers-color-scheme: dark) {
    :root { --app: #93c5fd; --app-fill: #1c2d46; background: #0f172a; }
  }
  .node.app rect { fill: var(--app-fill) !important; stroke: var(--app) !important; }
  ```

- **Layout.** Pele lays out with its own engine. Under Mermaid, dagre is the default;
  `config.layout: elk` selects the bundled ELK, which routes edges orthogonally. A layout name
  outside the bundled set falls back to dagre and is reported as `mermaid/layout-unsupported`.
- **Layer boundaries.** Under Mermaid's dagre, connect subgraph to subgraph in a layered
  overview: cross-boundary node edges cause Mermaid to ignore a subgraph's own direction,
  destroying horizontal rows. For exact node-to-node edges across boundaries use ELK and
  inspect the result, since the linked subgraph still loses its own direction.
  A layer of disconnected peers can use `direction TB` under a top-to-bottom parent to occupy
  one rank; chains use `direction LR`. Invisible `~~~` links can enforce a peer ordering.
- **Icons.** Use `node@{ icon: "mdi:account", form: "rounded", label: "Customer", pos: "b", h: 44 }`.
  The renderer discovers and caches Iconify packs automatically; unknown names fail with
  suggestions instead of becoming a question-mark tile. Brand icons come from `logos`, role
  icons from `mdi`. First use requires network access; cached packs work offline. When renders
  must match across machines, pin a pack to its npm release: `--icon-pack mdi=mdi@1.2.3`.
- **Label icons.** An icon beside a title is written inside the label: `api["fas:fa-server API"]`.
  Mermaid accepts only the pack names `fa`, `fas`, `far` and `fab` there, with `fa-` before the
  icon name. `fa` draws Font Awesome 4; `fas`, `far` and `fab` draw Font Awesome 6 solid,
  regular and brands. `--icon-pack fas=mdi` serves another Iconify pack under that name, so
  `fas:fa-account` draws `mdi:account`. Label icons keep their own colours, so a brand logo
  stays recognisable; a shape without a colour follows the label text. `--monochrome-icons`
  draws every label icon in the text colour, and under Pele every icon shape too.
- **Role palette.** Use `classDef` and `class` to style one role consistently. Colour encodes
  the role (caller, service, store, external); a dashed or dotted border encodes status (new,
  planned). A part keeps its role in every diagram of a set.
- **Legend.** `%% legend: app Service | data Store` draws a key of role colours, beside the
  title when it fits, else above the diagram; `%% legend-arrows: thick = main path` adds one
  line under it. Each role is a class the diagram's nodes or edges carry; list only those, with
  what they mean there. A role no element has is reported as `mermaid/legend-role-unused`.
- **Named edges.** Name an edge to style it: `api read@--> db`, then `class read storeLine`
  with a stroke-only `classDef`, because a `fill` floods the edge's curve. Choose ids outside
  Mermaid's keywords, such as `call` and `end`. A named edge keeps its style when edges are
  added; `linkStyle` indices follow declaration order, invisible links included, and shift.
  The class name also lands on the edge's group under Pele and on its path under Mermaid, so a
  shared look colours arrows by role. Under Mermaid:
  `.flowchart-link.store { stroke: var(--store) !important; }`, with
  `.arrowMarkerPath { fill: context-stroke; stroke: none; }` for matching arrowheads.
- **Fonts.** Text is laid out with the fonts installed on the rendering machine: the receipt's
  `fonts` names them, which explains a layout that differs between machines. `--font FILE`,
  once per weight or style, lays text out with that font file and embeds a WOFF2 subset of the
  glyphs used, so the SVG looks the same everywhere. Start `fontFamily` with the font's family,
  in the `--config` file for Pele, which reads no font from frontmatter. If you set
  `themeVariables.fontFamily`, it takes precedence, so name the family there too.
  `--preset archify` names JetBrains Mono. Some Mermaid theme paths discard hyphenated
  font-family values: check the PNG.
- **Exports.** PNG uses the SVG's natural viewBox dimensions at the requested scale, not an
  arbitrary 800-pixel browser viewport. PDF is one page at the diagram's size. HTML embeds the
  compiled SVG, so the recipient needs neither Mermaid nor network access. SVG is written one
  element per line, so a checked-in file diffs by element; its root id is
  `mermaid-arch-<output stem>`, so several inline into one page. CSS rules that match no
  element are dropped and coordinates shortened, which keeps the SVG small and diff-friendly.
- **Evidence and scope.** Name source files in `%% Evidence:` comments. Keep volatile values
  out of labels (counts, versions, dates, timings, line numbers): they go stale while the
  diagram still looks right. Split long request paths into sequence diagrams or drill-downs
  instead of shrinking an entire system into one screen.
  Mermaid stops at 50,000 characters of diagram text (`mermaid/too-large`); only `maxTextSize`
  in the `--config` file raises that. Pele has limits of its own, reported with the same code.
