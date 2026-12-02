"""The report's blocks, each drawn on one matplotlib Axes.

``docs`` is an ordered ``{label: results document}`` with the main run first.
Documents are results version 2 (``cactus.analysis``).

Plan: docs/plans/report.md, section 3
"""

import calendar

import numpy as np

from ..topology import Converter, iter_nodes
from .layout import BLACK, BOLD, LIGHT, MID, REGULAR, SIZE
from .unfold import unfold

THIN = " "  # thousands separator
DASH = "–"
MONTHS = [calendar.month_abbr[m] for m in range(1, 13)]


# --- numbers -----------------------------------------------------------------------


def format_int(x: float) -> str:
    """Rounded, with thin-space thousands separators: 10 031."""
    return f"{round(x):,}".replace(",", THIN).replace("-", "−")


def format_kwh(x: float) -> str:
    return format_int(x)


def format_pct(x: float, digits: int = 1, sign: bool = False) -> str:
    s = f"{100 * x:+.{digits}f}" if sign else f"{100 * x:.{digits}f}"
    return s.replace("-", "−") + THIN + "%"


def energy(doc) -> float:
    return doc["summary"]["energy_kwh"]


def source(doc) -> str | None:
    inp = doc.get("inputs") or {}
    return (inp.get("irradiance") or {}).get("source")


def unshaded_partner(docs: dict, label: str) -> str | None:
    """Label of the unshaded run of the same layout file as ``label``, if given.

    Runs are matched by the layout's SHA-256 in their ``inputs``.
    """
    doc = docs[label]
    if source(doc) in (None, "unshaded"):
        return None
    key = (doc.get("inputs") or {}).get("layout_sha256")
    for other, d in docs.items():
        if (
            other != label
            and source(d) == "unshaded"
            and (d.get("inputs") or {}).get("layout_sha256") == key
        ):
            return other
    return None


def comparable(docs: dict) -> list:
    """Labels of the runs with the main run's irradiance source and weather."""
    main = next(iter(docs.values()))
    weather = ((main.get("inputs") or {}).get("weather") or {}).get("sha256")
    return [
        k
        for k, d in docs.items()
        if source(d) == source(main)
        and ((d.get("inputs") or {}).get("weather") or {}).get("sha256") == weather
    ]


def heatmap_matrix(doc) -> np.ndarray:
    """Array power (W) as (365 days, 24 hours); NaN where no step was simulated."""
    m = np.full(8760, np.nan)
    m[np.asarray(doc["hours"], dtype=int)] = doc["hourly_w"]
    return m.reshape(365, 24)


def key_figure_values(docs: dict) -> list:
    """``[(value, unit, label)]`` for the key-figures row."""
    labels = list(docs)
    main = docs[labels[0]]
    s = main["summary"]
    out = [
        (format_kwh(s["energy_kwh"]), "kWh", "Annual energy"),
        (format_int(s["specific_yield_kwh_per_kwp"]), "kWh/kWp", "Specific yield"),
        (f"{s['rated_kwp']:.1f}", "kWp", "Installed power"),
        (f"{max(main['hourly_w'], default=0.0) / 1000:.1f}", "kW", "Peak hourly power"),
    ]
    partner = unshaded_partner(docs, labels[0])
    if partner is not None and energy(docs[partner]) > 0:
        loss = 1 - energy(main) / energy(docs[partner])
        out.append((format_pct(loss), "", "Shading loss"))
    others = [k for k in comparable(docs) if k != labels[0]]
    if others and energy(main) > 0:
        best = max(others, key=lambda k: energy(docs[k]))
        gain = energy(docs[best]) / energy(main) - 1
        out.append((format_pct(gain, sign=True), "", f"Best wiring: {best}"))
    return out


# --- page 1 blocks ------------------------------------------------------------------


def _bare(ax):
    ax.set_axis_off()
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)


def key_figures(ax, docs: dict):
    """One row of key figures: value large, label small beneath."""
    _bare(ax)
    values = key_figure_values(docs)
    n = 6
    for k, (value, unit, label) in enumerate(values):
        x = k / n
        ax.text(x, 0.45, value, fontsize=SIZE["figure"], fontweight=BOLD, va="baseline")
        if unit:
            ax.text(x, 0.12, f"{label}, {unit}", fontsize=SIZE["small"], va="baseline")
        else:
            ax.text(x, 0.12, label, fontsize=SIZE["small"], va="baseline")


def wiring_bars(ax, docs: dict):
    """Horizontal bars of annual energy per run, labelled, with the share of the main run."""
    labels = list(docs)
    vals = np.array([energy(docs[k]) for k in labels])
    y = np.arange(len(labels))[::-1]
    colours = [BLACK] + [MID] * (len(labels) - 1)
    ax.barh(y, vals, height=0.6, color=colours)
    top = vals.max() if len(vals) and vals.max() > 0 else 1.0
    for yy, v, k in zip(y, vals, labels, strict=True):
        rel = (
            ""
            if k == labels[0] or vals[0] <= 0
            else "  " + format_pct(v / vals[0] - 1, sign=True)
        )
        ax.text(
            v + 0.01 * top,
            yy,
            f"{format_kwh(v)} kWh{rel}",
            va="center",
            fontsize=SIZE["small"],
        )
    ax.set_yticks(y, labels)
    ax.tick_params(axis="y", length=0)
    ax.set_xlim(0, top * 1.5)
    ax.spines["left"].set_visible(False)
    ax.set_xlabel("Annual energy, kWh")
    ax.xaxis.set_major_formatter(_thin_formatter())


def _thin_formatter():
    from matplotlib.ticker import FuncFormatter

    return FuncFormatter(lambda v, _: format_int(v))


def monthly(ax, docs: dict):
    """Monthly energy: bars for the main run, a line per compared run."""
    labels = list(docs)
    x = np.arange(1, 13)

    def series(doc):
        m = doc["summary"]["monthly_kwh"]
        return np.array([m.get(str(k), m.get(k, 0.0)) for k in x], dtype=float)

    ax.bar(x, series(docs[labels[0]]), width=0.6, color=BLACK, label=labels[0])
    styles = ["-", "--", ":", "-."]
    for k, label in enumerate(labels[1:]):
        ax.plot(
            x,
            series(docs[label]),
            color=MID if k % 2 == 0 else LIGHT,
            linestyle=styles[(k // 2) % len(styles)],
            linewidth=1.0,
            label=label,
        )
    ax.set_xticks(x, [m[0] for m in MONTHS])
    ax.set_ylabel("kWh")
    ax.yaxis.set_major_formatter(_thin_formatter())
    ax.legend(
        loc="lower right",
        bbox_to_anchor=(1.0, 1.0),
        ncols=2,
        handlelength=2.0,
        borderaxespad=0.3,
    )
    ax.set_ylim(0, ax.get_ylim()[1])


def hourly(ax, doc, cax=None):
    """Day x hour heatmap of array power (kW) for the main run."""
    from matplotlib.colors import LinearSegmentedColormap

    m = heatmap_matrix(doc).T / 1000.0
    cmap = LinearSegmentedColormap.from_list("grey", ["#ffffff", BLACK]).with_extremes(
        bad="#ffffff"
    )
    im = ax.imshow(
        m,
        aspect="auto",
        origin="lower",
        cmap=cmap,
        vmin=0,
        vmax=max(np.nanmax(m), 1e-9) if np.isfinite(m).any() else 1.0,
        extent=(0.5, 365.5, -0.5, 23.5),
        interpolation="nearest",
    )
    starts = (
        np.cumsum([0] + [calendar.monthrange(2023, k)[1] for k in range(1, 12)]) + 1
    )
    ax.set_xticks(starts, [m_[0] for m_ in MONTHS])
    ax.set_yticks([0, 6, 12, 18, 23], ["0", "6", "12", "18", "23"])
    ax.set_ylabel("Hour")
    for side in ("left", "bottom"):
        ax.spines[side].set_visible(False)
    if cax is not None:
        cb = ax.figure.colorbar(im, cax=cax, orientation="horizontal")
        cb.outline.set_linewidth(0)
        cb.ax.tick_params(labelsize=SIZE["small"], length=2)
        _bar_label(cb, "Array power, kW")
    return im


def _bar_label(cb, label):
    """Colour bar label to the left of a horizontal bar, clear of the plot below."""
    cb.ax.set_ylabel(
        label, rotation=0, ha="right", va="center", fontsize=SIZE["small"], labelpad=4
    )


DARK, GREY, YELLOW = "#1f1f1f", "#bdbdbd", "#f2c200"


def pivot_colours():
    """Dark to grey below the pivot, grey to yellow above (plan
    docs/plans/report-maps.md, 3.7)."""
    from matplotlib.colors import LinearSegmentedColormap

    return LinearSegmentedColormap.from_list(
        "pivot", [(0.0, DARK), (0.5, GREY), (1.0, YELLOW)]
    )


def pivot_norm(vmin, pivot, vmax):
    """``PivotNorm``: [vmin, pivot] to [0, 0.5], [pivot, vmax] to [0.5, 1],
    linear in each half. A pivot outside [vmin, vmax] is clipped to the
    nearest end for the mapping."""
    from matplotlib.colors import Normalize

    class PivotNorm(Normalize):
        def __init__(self, vmin, pivot, vmax):
            super().__init__(vmin=vmin, vmax=vmax)
            self.pivot = pivot

        def __call__(self, value, clip=None):
            v = np.ma.asarray(value, dtype=float)
            lo, hi = float(self.vmin), float(self.vmax)
            p = min(max(float(self.pivot), lo), hi)
            below = 0.5 * (v - lo) / (p - lo) if p > lo else np.zeros_like(v) + 0.5
            above = 0.5 + 0.5 * (v - p) / (hi - p) if hi > p else np.zeros_like(v) + 0.5
            out = np.where(v <= p, below, above)
            return np.ma.masked_array(np.clip(out, 0.0, 1.0), mask=np.ma.getmask(v))

        def inverse(self, value):
            u = np.asarray(value, dtype=float)
            lo, hi = float(self.vmin), float(self.vmax)
            p = min(max(float(self.pivot), lo), hi)
            return np.where(
                u <= 0.5, lo + u / 0.5 * (p - lo), p + (u - 0.5) / 0.5 * (hi - p)
            )

    if not vmax > vmin:
        vmax = vmin + 1.0
    return PivotNorm(vmin, pivot, vmax)


def _layout_order(layout):
    flat = unfold(layout)
    height = {
        s: float(np.mean([layout.points[n][:, 2].mean() for n, _ in entries]))
        for s, entries in flat.items()
    }
    return flat, sorted(flat, key=lambda s: (-height[s], s))


def draw_map(
    ax,
    layout,
    values: dict,
    pivot: float,
    pivot_label: str,
    cax=None,
    label: str = "",
    reverse: bool = False,
    missing_label: str | None = None,
):
    """Surfaces unfolded and stacked (highest first), modules coloured on one
    dark-grey-yellow scale with ``pivot`` at the grey middle. ``reverse``:
    low values yellow. ``values[name]`` may be ``None`` (e.g. never paid back):
    drawn at the dark end, ``missing_label`` names that end on the bar."""
    from matplotlib.collections import PolyCollection

    flat, order = _layout_order(layout)
    finite = np.array([v for v in values.values() if v is not None], dtype=float)
    if finite.size == 0:
        finite = np.array([pivot])
    vmin, vmax = float(finite.min()), float(finite.max())
    if reverse:
        vmin, vmax = min(vmin, pivot), max(vmax, pivot)
    if any(v is None for v in values.values()):
        # a zone beyond the data for the missing values, so they sit darkest
        span = max(vmax - vmin, abs(pivot), 1.0)
        if reverse:
            vmax = vmax + 0.25 * span
        else:
            vmin = vmin - 0.25 * span
    norm = pivot_norm(vmin, pivot, vmax)
    cmap = pivot_colours().reversed() if reverse else pivot_colours()
    dark_end = vmax if reverse else vmin
    gap, y, width = 0.6, 0.0, 0.0
    polys, vals = [], []
    for s in order:
        entries = flat[s]
        h = max(float(p[:, 1].max()) for _, p in entries)
        for name, p in entries:
            polys.append(p + [0.0, y - h])
            v = values[name]
            vals.append(dark_end if v is None else v)
        width = max(width, max(float(p[:, 0].max()) for _, p in entries))
        ax.text(-0.3, y - h / 2, s, ha="right", va="center", fontsize=SIZE["small"])
        y -= h + gap
    coll = PolyCollection(
        polys, array=np.array(vals), cmap=cmap, norm=norm, edgecolors="white"
    )
    coll.set_linewidth(0.2)
    ax.add_collection(coll)
    ax.set_xlim(-0.3, width)
    ax.set_ylim(y + gap, 0.0)
    ax.set_aspect("equal", adjustable="box", anchor="NW")
    ax.set_axis_off()
    if cax is not None:
        cb = ax.figure.colorbar(coll, cax=cax, orientation="horizontal")
        cb.outline.set_linewidth(0)
        p = min(max(pivot, vmin), vmax)
        ticks = [vmin, p, vmax]
        names = [
            format_int(vmin),
            f"{format_int(pivot)} {pivot_label}",
            format_int(vmax),
        ]
        if missing_label is not None:
            names[-1 if reverse else 0] = missing_label
        keep_t, keep_n = [], []
        for t, nm in zip(ticks, names, strict=True):
            if keep_t and abs(t - keep_t[-1]) <= 1e-9 * max(1.0, abs(t)):
                keep_n[-1] = names[1]  # the pivot's label wins at a shared end
                continue
            keep_t.append(t)
            keep_n.append(nm)
        cb.set_ticks(keep_t, labels=keep_n)
        cb.ax.tick_params(labelsize=SIZE["small"], length=2)
        _bar_label(cb, label)
    return coll


def surface_map(ax, layout, doc, cax=None):
    """Page 1 map: annual effective irradiation (kWh/m2a); pivot at the
    break-even irradiation when the run has carbon, else the median."""
    values = {k: v["irradiation_kwh_m2"] for k, v in doc["modules"].items()}
    if doc.get("carbon"):
        pivot, plabel = doc["carbon"]["breakeven_irradiation_kwh_m2"], "break-even"
    else:
        pivot, plabel = float(np.median(list(values.values()))), "median"
    return draw_map(
        ax, layout, values, pivot, plabel, cax, "Effective irradiation, kWh/m\u00b2a"
    )


def carbon_map(ax, layout, doc, cax=None):
    """Carbon payback per module (years): short yellow, pivot at the lifetime,
    never-repaid modules at the dark end."""
    values = {k: v.get("payback_years") for k, v in doc["modules"].items()}
    life = doc["carbon"]["lifetime_years"]
    return draw_map(
        ax,
        layout,
        values,
        float(life),
        "lifetime",
        cax,
        "Carbon payback, years",
        reverse=True,
        missing_label="never",
    )


def shading_loss(entry) -> float | None:
    """Irradiation shading loss of one module: 1 - shaded / unshaded."""
    u = entry.get("irradiation_unshaded_kwh_m2")
    if not u:
        return None
    return 1.0 - entry["irradiation_kwh_m2"] / u


def loss_map(ax, layout, doc, cax=None):
    """Irradiation shading loss per module (%), signed, pivot at the median."""
    values = {}
    for k, v in doc["modules"].items():
        loss = shading_loss(v)
        values[k] = None if loss is None else 100.0 * loss
    finite = [v for v in values.values() if v is not None]
    pivot = float(np.median(finite)) if finite else 0.0
    return draw_map(ax, layout, values, pivot, "median", cax, "Shading loss, %")


def carbon_rows(doc) -> list:
    """Rows of the page-2 carbon table: system then each surface."""
    c = doc["carbon"]

    def row(name, b):
        pb = b["payback_years"]
        return [
            name,
            format_int(b["embodied_modules_kg"]),
            format_int(b["embodied_converters_kg"]),
            format_int(b["avoided_kg_per_year"]),
            "never" if pb is None else f"{pb:.1f}",
        ]

    rows = [row("System", c["system"])]
    rows += [row(name, b) for name, b in sorted(c["surfaces"].items())]
    return rows


CARBON_HEAD = ["", "Modules, kg", "Converters, kg", "Avoided, kg/a", "Payback, a"]


def carbon_notes(doc) -> list:
    """Footer lines of page 2."""
    lines = []
    c = doc.get("carbon")
    if c:
        i = c["intensity"]
        f = c["factors"]
        lines.append(
            f"Grid intensity: {i['file']} sha256 {i['sha256'][:12]}, {i['resolution']}, "
            f"mean {1000 * i['mean_kg_per_kwh']:.1f} g/kWh, shifted {i['offset_hours']:+d} h "
            f"from UTC; energy-weighted {1000 * c['energy_weighted_intensity_kg_per_kwh']:.1f} "
            "g/kWh. Grid year with a typical weather year."
        )
        lines.append(
            f"Lifetime {c['lifetime_years']} years, output falling "
            f"{100 * c['degradation_per_year']:.2f} %/yr (linear). Every kWh offsets "
            "grid electricity."
        )
        lines.append("Converters: " + f["converter"]["source"])
        if c["outside_range_converters"]:
            lines.append(
                f"{c['outside_range_converters']} converters lie outside 2.5-20 kW: "
                "per-kWp value held at the nearest end (an optimiser may be "
                "overestimated up to 5x)."
            )
        types = sorted(t for t in doc["components"]["modules"] if t in f["modules"])
        srcs = {f["modules"][t]["source"] for t in types}
        lines.append(
            "Modules: "
            + ", ".join(
                f"{t} {f['modules'][t]['kgco2e_per_m2']:g} kgCO2e/m\u00b2"
                for t in types
            )
            + ". "
            + " ".join(s for s in srcs if not s.startswith("as "))
        )
    lines.append(
        "Shading loss: Radiance irradiation (with reflections) against the same "
        "surfaces with an unobstructed isotropic sky; reflections can make it negative."
    )
    return lines


def assumptions(doc, layout) -> list:
    """Lines of the footer: method, models, efficiencies, sampling, inputs."""
    inp = doc.get("inputs") or {}
    irr = inp.get("irradiance") or {}
    src = irr.get("source")
    lines = []
    if src == "radiance":
        rad = irr.get("radiance") or {}
        settings = rad.get("settings") or {}
        total = " ".join(settings.get("total") or [])
        lines.append(
            f"Irradiance: Radiance, {rad.get('method', 'method not recorded')}, "
            f"sun {rad.get('sun_method', 'not recorded')}"
            + (f", {total}" if total else "")
            + "."
        )
    elif src == "sensors":
        lines.append("Irradiance: stored results at sensor points.")
    elif src == "unshaded":
        lines.append(
            "Irradiance: weather file only, no shading (isotropic sky, ground reflection)."
        )
    else:
        lines.append("Irradiance: source not recorded.")
    specs = [layout.spec(m.module_type) for m in layout.topology.modules]
    a_r = sorted({s.iam_a_r for s in specs})
    noct = sorted({s.noct for s in specs})
    lines.append(
        "Angular loss: Martin-Ruiz, a_r "
        + ", ".join(f"{v:g}" for v in a_r)
        + ". Cell temperature: Ross, NOCT "
        + ", ".join(f"{v:g}" for v in noct)
        + " °C."
    )
    eff: dict[str, set] = {}
    for _, node, _ in iter_nodes(layout.topology):
        if isinstance(node, Converter):
            eff.setdefault(node.kind, set()).add(node.efficiency)
    if eff:
        lines.append(
            "Converter efficiency: "
            + "; ".join(
                f"{kind} " + ", ".join(f"{v:g}" for v in sorted(vals))
                for kind, vals in sorted(eff.items())
            )
            + "."
        )
    else:
        lines.append(
            "No converters in the topology: array DC power at the maximum power point."
        )
    every = inp.get("every_day")
    hps = doc.get("hours_per_step", doc["summary"].get("hours_per_step", 1.0))
    if every and every > 1:
        lines.append(f"Sampling: every {every}th day, scaled to a year (x{hps:.2f}).")
    weather = inp.get("weather") or {}
    sha = weather.get("sha256", "")
    lay = inp.get("layout_sha256", "")
    if inp:
        lines.append(
            f"Inputs: {weather.get('file', '?')} sha256 {sha[:12]}, layout sha256 {lay[:12]}."
        )
    else:
        lines.append("Inputs: not recorded.")
    warns = doc.get("warnings") or []
    if warns:
        more = f" ({len(warns) - 2} more in the appendix)" if len(warns) > 2 else ""
        lines.append("Warnings: " + "; ".join(warns[:2]) + more)
    else:
        lines.append("Warnings: none.")
    return lines


def footer(ax, doc, layout):
    """Assumptions, warnings and input hashes, in small type."""
    _bare(ax)
    lines = assumptions(doc, layout)
    n = len(lines)
    for k, line in enumerate(lines):
        ax.text(
            0,
            1 - (k + 0.8) / max(n, 1),
            line,
            fontsize=SIZE["small"],
            fontweight=REGULAR,
            va="baseline",
            wrap=True,
        )


# --- appendix tables -----------------------------------------------------------------


def converter_table(doc) -> tuple:
    rows = [[path, format_kwh(v)] for path, v in doc["converters"].items()]
    return ("Energy per converter", ["Converter", "kWh"], ["left", "right"], rows)


def module_table(doc) -> tuple:
    mods = doc["modules"].values()
    actual = any("actual_kwh" in v for v in mods)
    ideal = any("ideal_kwh" in v for v in mods)
    head = ["Module", "Surface", "kWh/m\u00b2a"]
    head += (["Delivered kWh"] if actual else []) + (["Ideal kWh"] if ideal else [])
    align = ["left", "left", "right"] + ["right"] * (actual + ideal)
    rows = []
    for name, v in doc["modules"].items():
        row = [name, v.get("surface") or DASH, format_int(v["irradiation_kwh_m2"])]
        if actual:
            row.append(f"{v['actual_kwh']:.1f}" if "actual_kwh" in v else DASH)
        if ideal:
            row.append(f"{v['ideal_kwh']:.1f}" if "ideal_kwh" in v else DASH)
        rows.append(row)
    title = "Modules: annual effective irradiation"
    if actual:
        title += "; delivered = share of the array output"
    if ideal:
        title += "; ideal = module alone at its maximum power point"
    return (title, head, align, rows)


def electrical_loss_table(doc) -> tuple | None:
    """Electrical shading loss per module (module detail runs): ideal unshaded
    against ideal shaded."""
    mods = doc["modules"]
    if not any("ideal_unshaded_kwh" in v and "ideal_kwh" in v for v in mods.values()):
        return None
    rows = []
    for name, v in mods.items():
        u, sh = v.get("ideal_unshaded_kwh"), v.get("ideal_kwh")
        if u is None or sh is None:
            continue
        rows.append(
            [name, f"{u:.1f}", f"{sh:.1f}", format_pct(1 - sh / u) if u > 0 else DASH]
        )
    return (
        "Electrical shading loss per module (each at its own maximum power point)",
        ["Module", "Unshaded kWh", "Shaded kWh", "Loss"],
        ["left", "right", "right", "right"],
        rows,
    )


def shading_tables(docs: dict) -> list:
    """One monthly table per run that has an unshaded partner."""
    out = []
    for label, doc in docs.items():
        partner = unshaded_partner(docs, label)
        if partner is None:
            continue
        a = doc["summary"]["monthly_kwh"]
        b = docs[partner]["summary"]["monthly_kwh"]
        rows = []
        for k in range(1, 13):
            va, vb = a.get(str(k), a.get(k, 0.0)), b.get(str(k), b.get(k, 0.0))
            loss = format_pct(1 - va / vb) if vb > 0 else DASH
            rows.append([MONTHS[k - 1], format_kwh(va), format_kwh(vb), loss])
        ea, eb = energy(doc), energy(docs[partner])
        rows.append(
            [
                "Year",
                format_kwh(ea),
                format_kwh(eb),
                format_pct(1 - ea / eb) if eb > 0 else DASH,
            ]
        )
        out.append(
            (
                f"{label} against {partner}, kWh",
                ["Month", "Shaded", "Unshaded", "Loss"],
                ["left", "right", "right", "right"],
                rows,
            )
        )
    return out


def component_table(doc) -> tuple:
    c = doc["components"]
    rows = [[f"Modules: {k}", format_int(v)] for k, v in c["modules"].items()]
    rows += [
        ["Cells", format_int(c["cells"])],
        ["Bypass diodes", format_int(c["bypass_diodes"])],
        ["Blocking diodes", format_int(c["blocking_diodes"])],
    ]
    rows += [[f"Converters: {k}", format_int(v)] for k, v in c["converters"].items()]
    return ("Components", ["Part", "Count"], ["left", "right"], rows)


def run_table(docs: dict) -> tuple:
    rows = []
    for label, d in docs.items():
        s = d["summary"]
        rows.append(
            [
                label,
                source(d) or DASH,
                format_kwh(s["energy_kwh"]),
                format_int(s["specific_yield_kwh_per_kwp"]),
            ]
        )
    return (
        "Runs",
        ["Run", "Irradiance", "kWh", "kWh/kWp"],
        ["left", "left", "right", "right"],
        rows,
    )


def warning_lines(doc) -> list:
    return list(doc.get("warnings") or [])
