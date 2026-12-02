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


def map_colours():
    from matplotlib.colors import LinearSegmentedColormap

    return LinearSegmentedColormap.from_list("map", ["#ebebeb", BLACK])


def surface_map(ax, layout, doc, cax=None):
    """Each surface unfolded into its own plane, modules coloured by annual
    effective irradiation (kWh/m2a). Surfaces are stacked, highest first."""
    from matplotlib.collections import PolyCollection
    from matplotlib.colors import Normalize

    flat = unfold(layout)
    height = {
        s: float(np.mean([layout.points[n][:, 2].mean() for n, _ in entries]))
        for s, entries in flat.items()
    }
    order = sorted(flat, key=lambda s: (-height[s], s))
    values = {k: v["irradiation_kwh_m2"] for k, v in doc["modules"].items()}
    allv = np.array(list(values.values()), dtype=float)
    norm = Normalize(vmin=float(allv.min()), vmax=float(allv.max()) or 1.0)
    gap = 0.6
    y = 0.0
    polys, vals = [], []
    width = 0.0
    for s in order:
        entries = flat[s]
        h = max(float(p[:, 1].max()) for _, p in entries)
        for name, p in entries:
            polys.append(p + [0.0, y - h])
            vals.append(values[name])
        width = max(width, max(float(p[:, 0].max()) for _, p in entries))
        ax.text(-0.3, y - h / 2, s, ha="right", va="center", fontsize=SIZE["small"])
        y -= h + gap
    coll = PolyCollection(
        polys, array=np.array(vals), cmap=map_colours(), norm=norm, edgecolors="white"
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
        cb.ax.tick_params(labelsize=SIZE["small"], length=2)
        cb.ax.xaxis.set_major_formatter(_thin_formatter())
        _bar_label(cb, "Effective irradiation, kWh/m\u00b2a")
    return coll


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
    module_level = any("ideal_kwh" in v for v in doc["modules"].values())
    head = ["Module", "Surface", "kWh/m²a"] + (["kWh"] if module_level else [])
    align = ["left", "left", "right"] + (["right"] if module_level else [])
    rows = []
    for name, v in doc["modules"].items():
        row = [name, v.get("surface") or DASH, format_int(v["irradiation_kwh_m2"])]
        if module_level:
            row.append(f"{v['ideal_kwh']:.1f}" if "ideal_kwh" in v else DASH)
        rows.append(row)
    title = "Modules: annual effective irradiation" + (
        " and module-level energy (before converter losses)" if module_level else ""
    )
    return (title, head, align, rows)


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
