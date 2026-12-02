"""Page grid, type and colours of the report.

A4 portrait, 15 mm margins, 12 columns with 4 mm gutters, a 4 mm baseline
grid. One typeface (Inter, shipped in ``cactus/data/fonts``, SIL OFL) in two
weights. Neutral colours: black, one mid grey and one light grey.

All positions are in millimetres from the top-left corner of the page.

Plan: docs/plans/report.md, section 3
"""

from contextlib import contextmanager
from importlib import resources

PAGE_W, PAGE_H = 210.0, 297.0
MARGIN = 15.0
COLUMNS = 12
GUTTER = 4.0
BASELINE = 4.0
CONTENT_W = PAGE_W - 2 * MARGIN
COLUMN_W = (CONTENT_W - (COLUMNS - 1) * GUTTER) / COLUMNS
TOP, BOTTOM = MARGIN, PAGE_H - MARGIN

BLACK = "#000000"
MID = "#808080"
LIGHT = "#c8c8c8"
RULE_W = 0.4  # pt

FONT = "Inter"
SIZE = {"title": 16, "figure": 13, "head": 8, "body": 7, "small": 6}
REGULAR, BOLD = "normal", "semibold"


def col_x(col: int) -> float:
    """Left edge (mm) of column ``col`` (1 to 12)."""
    if not 1 <= col <= COLUMNS:
        raise ValueError(f"column must be 1 to {COLUMNS}, got {col}")
    return MARGIN + (col - 1) * (COLUMN_W + GUTTER)


def span_w(first: int, last: int) -> float:
    """Width (mm) from the left of column ``first`` to the right of ``last``."""
    return col_x(last) + COLUMN_W - col_x(first)


def mm_to_inch(v: float) -> float:
    return v / 25.4


def axes_mm(fig, x: float, y: float, w: float, h: float):
    """Axes at (x, y) mm from the page's top left, ``w`` x ``h`` mm."""
    return fig.add_axes((x / PAGE_W, 1 - (y + h) / PAGE_H, w / PAGE_W, h / PAGE_H))


def text_mm(fig, x: float, y: float, s: str, size="body", weight=REGULAR, **kw):
    """Text with its baseline at ``y`` mm from the top."""
    kw.setdefault("va", "baseline")
    kw.setdefault("ha", "left")
    kw.setdefault("color", BLACK)
    return fig.text(
        x / PAGE_W,
        1 - y / PAGE_H,
        s,
        fontsize=SIZE.get(size, size),
        fontweight=weight,
        **kw,
    )


def rule_mm(fig, y: float, x0: float = MARGIN, x1: float = PAGE_W - MARGIN):
    """A thin horizontal rule at ``y`` mm."""
    from matplotlib.lines import Line2D

    fig.add_artist(
        Line2D(
            [x0 / PAGE_W, x1 / PAGE_W],
            [1 - y / PAGE_H, 1 - y / PAGE_H],
            color=BLACK,
            linewidth=RULE_W,
        )
    )


def font_files() -> list:
    folder = resources.files("cactus") / "data" / "fonts"
    files = [folder / "Inter-Regular.ttf", folder / "Inter-SemiBold.ttf"]
    for f in files:
        if not f.is_file():
            raise RuntimeError(f"report font missing from the package: {f}")
    return [str(f) for f in files]


@contextmanager
def style():
    """matplotlib settings for the report, restored afterwards."""
    import matplotlib
    from matplotlib import font_manager

    for f in font_files():
        font_manager.fontManager.addfont(f)
    rc = {
        "font.family": FONT,
        "font.size": SIZE["body"],
        "pdf.fonttype": 42,  # TrueType: text stays text in the PDF
        "axes.edgecolor": BLACK,
        "axes.linewidth": RULE_W,
        "axes.labelsize": SIZE["body"],
        "axes.titlesize": SIZE["head"],
        "axes.spines.top": False,
        "axes.spines.right": False,
        "xtick.labelsize": SIZE["small"],
        "ytick.labelsize": SIZE["small"],
        "xtick.major.width": RULE_W,
        "ytick.major.width": RULE_W,
        "xtick.major.size": 2,
        "ytick.major.size": 2,
        "xtick.color": BLACK,
        "ytick.color": BLACK,
        "legend.fontsize": SIZE["small"],
        "legend.frameon": False,
        "figure.dpi": 100,
        "savefig.dpi": 300,
    }
    with matplotlib.rc_context(rc):
        yield
