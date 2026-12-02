"""The standard PDF report: one page plus an appendix (plan docs/plans/report.md).

    make_report(main, layout, out, compare={"label": path, ...}, title=None)

Reads results files of version 2 (``cactus.analysis``). Needs matplotlib
(``pip install "solar-cactus[report]"``).

Page 1: title band, key figures, wiring comparison, monthly energy, hourly
production, surface map, footer with assumptions. Appendix: runs, components,
shaded against unshaded per month, energy per converter, modules, warnings.
"""

import datetime
import textwrap
from pathlib import Path

from .. import __version__
from ..analysis import read_results
from ..layout import read_layout
from . import figures as fig_
from .layout import (
    BASELINE,
    BOLD,
    BOTTOM,
    CONTENT_W,
    GUTTER,
    MARGIN,
    PAGE_H,
    PAGE_W,
    TOP,
    axes_mm,
    col_x,
    mm_to_inch,
    rule_mm,
    span_w,
    style,
    text_mm,
)

__all__ = ["make_report"]

INSTALL = 'the report needs matplotlib: pip install "solar-cactus[report]"'


def _label(path: Path) -> str:
    path = Path(path)
    return path.parent.name if path.name == "results.json" else path.stem


def _load(main, layout, compare):
    lay = read_layout(layout)
    names = {m.name for m in lay.topology.modules}
    docs = {}
    main_label = _label(main)
    for label, path in [(main_label, main), *dict(compare or {}).items()]:
        if label in docs:
            raise ValueError(f"run label {label!r} is used twice")
        doc = read_results(path)
        if doc["version"] < 2:
            raise ValueError(
                f"{path}: results version {doc['version']}; the report needs "
                "version 2 (run it again with this version of CACTUS)"
            )
        if set(doc["modules"]) != names:
            raise ValueError(
                f"{path}: its module names differ from the layout {layout} "
                "(the report compares runs of the same modules)"
            )
        docs[label] = doc
    return lay, docs


def make_report(
    main, layout, out, compare: dict | None = None, title: str | None = None
) -> Path:
    """Write the report for results file ``main`` to ``out`` (PDF).

    ``layout``: the layout file of the main run (its geometry draws the map).
    ``compare``: ``{label: results file}`` of other runs of the same modules
    (other wirings, the unshaded run). Raises ``ValueError`` if a results file
    is version 1 or its module names differ from the layout's.
    """
    lay, docs = _load(main, layout, compare)
    try:
        from matplotlib.backends.backend_pdf import PdfPages
    except ImportError as err:
        raise RuntimeError(INSTALL) from err
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    title = title or next(iter(docs))
    with (
        style(),
        PdfPages(
            out, metadata={"Title": title, "Creator": f"CACTUS {__version__}"}
        ) as pdf,
    ):
        pages = [_page_one(title, lay, docs)]
        second = _page_two(title, lay, next(iter(docs.values())))
        if second is not None:
            pages.append(second)
        pages += _appendix(title, docs)
        for n, page in enumerate(pages, start=1):
            text_mm(
                page,
                PAGE_W - MARGIN,
                PAGE_H - MARGIN + 6,
                f"{n}/{len(pages)}",
                "small",
                ha="right",
            )
            pdf.savefig(page)
    return out


def _figure():
    from matplotlib.figure import Figure

    return Figure(figsize=(mm_to_inch(PAGE_W), mm_to_inch(PAGE_H)))


def _page_one(title, lay, docs):
    page = _figure()
    main = next(iter(docs.values()))
    inp = main.get("inputs") or {}
    weather = (inp.get("weather") or {}).get("file", "weather not recorded")
    site = lay.site
    where = (
        f"{abs(site.latitude):.2f}°{'N' if site.latitude >= 0 else 'S'}, "
        f"{abs(site.longitude):.2f}°{'E' if site.longitude >= 0 else 'W'}"
        if site is not None
        else "site not given"
    )
    today = datetime.date.today().isoformat()
    x0 = MARGIN
    text_mm(page, x0, TOP + 7, title, "title", BOLD)
    text_mm(
        page,
        x0,
        TOP + 15,
        f"{where}    Weather {weather}    {today}    CACTUS {__version__}",
        "body",
    )
    rule_mm(page, TOP + 20)

    fig_.key_figures(axes_mm(page, x0, TOP + 24, CONTENT_W, 16), docs)
    rule_mm(page, TOP + 44)

    y = TOP + 52
    text_mm(page, col_x(1), y, "Annual energy per run", "head", BOLD)
    text_mm(page, col_x(7), y, "Monthly energy", "head", BOLD)
    left = 26.0  # room for run labels
    fig_.wiring_bars(
        axes_mm(page, col_x(1) + left, y + 4, span_w(1, 6) - left, 44), docs
    )
    fig_.monthly(axes_mm(page, col_x(7) + 12, y + 10, span_w(7, 12) - 12, 38), docs)

    y = TOP + 116
    text_mm(page, col_x(1), y, f"Hourly production, {next(iter(docs))}", "head", BOLD)
    fig_.hourly(
        axes_mm(page, col_x(1) + 8, y + 4, CONTENT_W - 8, 28),
        main,
        cax=axes_mm(page, col_x(10), y - 2.5, span_w(10, 12), 1.2),
    )

    y = TOP + 168
    text_mm(page, col_x(1), y, "Surfaces, unfolded", "head", BOLD)
    fig_.surface_map(
        axes_mm(page, col_x(1) + 8, y + 4, CONTENT_W - 8, 60),
        lay,
        main,
        cax=axes_mm(page, col_x(10), y - 2.5, span_w(10, 12), 1.2),
    )

    rule_mm(page, BOTTOM - 30)
    fig_.footer(axes_mm(page, MARGIN, BOTTOM - 28, CONTENT_W, 26), main, lay)
    return page


def _page_two(title, lay, main):
    """Carbon payback and shading loss maps (plan docs/plans/report-maps.md,
    3.8). ``None`` when the main run has neither (an unshaded run)."""
    has_carbon = bool(main.get("carbon"))
    has_loss = any("irradiation_unshaded_kwh_m2" in v for v in main["modules"].values())
    if not (has_carbon or has_loss):
        return None
    page = _figure()
    text_mm(page, MARGIN, TOP + 7, "Carbon and shading", "title", BOLD)
    text_mm(page, MARGIN, TOP + 15, title, "body")
    rule_mm(page, TOP + 20)
    y = TOP + 30
    if has_carbon:
        c = main["carbon"]
        pb = c["system"]["payback_years"]
        text_mm(page, col_x(1), y, "Carbon payback", "head", BOLD)
        text_mm(
            page,
            col_x(1),
            y + 5,
            "System: "
            + ("not repaid within the lifetime" if pb is None else f"{pb:.1f} years")
            + f"; break-even irradiation {fig_.format_int(c['breakeven_irradiation_kwh_m2'])}"
            " kWh/m\u00b2a",
            "body",
        )
        fig_.carbon_map(
            axes_mm(page, col_x(1) + 8, y + 9, CONTENT_W - 8, 62),
            lay,
            main,
            cax=axes_mm(page, col_x(9), y - 2.5, span_w(9, 12), 1.2),
        )
        y += 76
        widths = [30, 35, 35, 35, 25]
        xs = [MARGIN]
        for w in widths[:-1]:
            xs.append(xs[-1] + w)
        for k, head in enumerate(fig_.CARBON_HEAD):
            x = xs[k] + (0 if k == 0 else widths[k])
            text_mm(page, x, y, head, "small", BOLD, ha="left" if k == 0 else "right")
        rule_mm(page, y + 1.2, MARGIN, MARGIN + sum(widths))
        for row in fig_.carbon_rows(main):
            y += BASELINE
            for k, cell in enumerate(row):
                x = xs[k] + (0 if k == 0 else widths[k])
                text_mm(page, x, y, cell, "small", ha="left" if k == 0 else "right")
        y += 12
    if has_loss:
        text_mm(page, col_x(1), y, "Shading loss", "head", BOLD)
        fig_.loss_map(
            axes_mm(page, col_x(1) + 8, y + 4, CONTENT_W - 8, 62),
            lay,
            main,
            cax=axes_mm(page, col_x(9), y - 2.5, span_w(9, 12), 1.2),
        )
    rule_mm(page, BOTTOM - 30)
    notes = fig_.carbon_notes(main)
    ny = BOTTOM - 25
    for line in notes:
        for part in textwrap.wrap(line, 150):
            text_mm(page, MARGIN, ny, part, "small")
            ny += 3.2
    return page


# --- appendix: tables flowing through two frames per page ------------------------------


class _Flow:
    """Writes tables top to bottom through two columns per page."""

    def __init__(self, title):
        self.title = title
        self.pages = []
        self.frame_w = (CONTENT_W - GUTTER) / 2
        self._new_page()

    def _new_page(self):
        page = _figure()
        text_mm(page, MARGIN, TOP + 4, f"{self.title}: appendix", "head", BOLD)
        rule_mm(page, TOP + 8)
        self.pages.append(page)
        self.page = page
        self.frame = 0
        self.y = TOP + 16

    def _next_frame(self):
        if self.frame == 0:
            self.frame = 1
            self.y = TOP + 16
        else:
            self._new_page()

    @property
    def x(self):
        return MARGIN + self.frame * (self.frame_w + GUTTER)

    def _room(self, lines):
        return self.y + lines * BASELINE <= BOTTOM

    def heading(self, s):
        if not self._room(4):
            self._next_frame()
        text_mm(self.page, self.x, self.y, s, "body", BOLD)
        self.y += BASELINE * 1.5

    def table(self, title, head, align, rows):
        self.heading(title)
        weights = [2.0 if a == "left" else 1.0 for a in align]
        total = sum(weights)
        edges = [0.0]
        for w in weights:
            edges.append(edges[-1] + w / total * self.frame_w)

        def row(values, weight):
            for k, (v, a) in enumerate(zip(values, align, strict=True)):
                x = self.x + (edges[k] if a == "left" else edges[k + 1])
                text_mm(self.page, x, self.y, str(v), "small", weight, ha=a)
            self.y += BASELINE

        row(head, BOLD)
        rule_mm(self.page, self.y - BASELINE + 1.2, self.x, self.x + self.frame_w)
        for r in rows:
            if not self._room(1):
                self._next_frame()
                text_mm(self.page, self.x, self.y, f"{title} (continued)", "body", BOLD)
                self.y += BASELINE * 1.5
                row(head, BOLD)
            row(r, "normal")
        self.y += BASELINE

    def lines(self, title, lines, width=72):
        self.heading(title)
        for line in lines:
            for part in textwrap.wrap(line, width) or [""]:
                if not self._room(1):
                    self._next_frame()
                text_mm(self.page, self.x, self.y, part, "small")
                self.y += BASELINE * 0.85
        self.y += BASELINE


def _appendix(title, docs):
    main = next(iter(docs.values()))
    flow = _Flow(title)
    flow.table(*fig_.run_table(docs))
    flow.table(*fig_.component_table(main))
    for t in fig_.shading_tables(docs):
        flow.table(*t)
    flow.table(*fig_.converter_table(main))
    flow.table(*fig_.module_table(main))
    loss = fig_.electrical_loss_table(main)
    if loss is not None:
        flow.table(*loss)
    flow.lines("Warnings", fig_.warning_lines(main) or ["None."])
    return flow.pages
