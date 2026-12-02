"""Panelizer for flat rectangular surfaces, without Rhino (plan docs/plans/build-v0.1.md, section 8).

A surface is a rectangle given by an origin (its lower left corner), a unit
vector along its bottom edge and a unit vector up its side; the outward normal
is their cross product. Modules are placed in a grid of rows and columns with
gaps, starting at the origin, and only where a whole module fits. Every cell
of a module gets a point at its centre and the surface normal.

Cell order inside a module follows its module type's circuit (depth-first
``Cells``). ``ModuleGeometry.order`` states how that order maps onto the
module's cell grid: ``"columns"`` fills column by column (left to right,
bottom to top in each column), so consecutive cells, and hence each bypass
diode group of ``bypass_circuit``, are whole columns; ``"rows"`` fills row by
row.
"""

from dataclasses import dataclass

import numpy as np

from .layout import Layout, ModuleSpec, Site
from .topology import Module, Topology


@dataclass(frozen=True)
class ModuleGeometry:
    """Physical size of a module type and its cell grid."""

    width: float  # m, along the surface's bottom edge
    height: float  # m, up the surface
    rows: int
    cols: int
    order: str = "columns"

    def __post_init__(self):
        if not (self.width > 0 and self.height > 0):
            raise ValueError("module width and height must be > 0")
        if self.rows < 1 or self.cols < 1:
            raise ValueError("rows and cols must be >= 1")
        if self.order not in ("columns", "rows"):
            raise ValueError("order must be 'columns' or 'rows'")

    @property
    def n_cells(self) -> int:
        return self.rows * self.cols

    def cell_offsets(self) -> np.ndarray:
        """(n_cells, 2) cell centres in module coordinates (m), in circuit order."""
        dx, dy = self.width / self.cols, self.height / self.rows
        rr, cc = np.meshgrid(np.arange(self.rows), np.arange(self.cols), indexing="ij")
        if self.order == "columns":
            r, c = rr.T.ravel(), cc.T.ravel()
        else:
            r, c = rr.ravel(), cc.ravel()
        return np.stack([(c + 0.5) * dx, (r + 0.5) * dy], axis=1)


@dataclass(frozen=True)
class Surface:
    name: str
    origin: tuple
    x_dir: tuple
    y_dir: tuple
    width: float
    height: float

    def __post_init__(self):
        x = np.asarray(self.x_dir, dtype=float)
        y = np.asarray(self.y_dir, dtype=float)
        if x.shape != (3,) or y.shape != (3,) or np.asarray(self.origin).shape != (3,):
            raise ValueError("origin, x_dir and y_dir must be 3-vectors")
        if np.linalg.norm(x) < 1e-9 or np.linalg.norm(y) < 1e-9:
            raise ValueError("x_dir and y_dir must be non-zero")
        x, y = x / np.linalg.norm(x), y / np.linalg.norm(y)
        if abs(x @ y) > 1e-6:
            raise ValueError("x_dir and y_dir must be perpendicular")
        if not (self.width > 0 and self.height > 0):
            raise ValueError("surface width and height must be > 0")
        object.__setattr__(self, "x_dir", tuple(x))
        object.__setattr__(self, "y_dir", tuple(y))

    @property
    def normal(self) -> np.ndarray:
        return np.cross(self.x_dir, self.y_dir)

    @classmethod
    def vertical(cls, name, origin, azimuth, width, height):
        """A vertical rectangle facing ``azimuth`` (degrees, 0 north, 90 east)."""
        a = np.radians(azimuth)
        normal = np.array([np.sin(a), np.cos(a), 0.0])
        x_dir = np.cross(
            np.array([0.0, 0.0, 1.0]), normal
        )  # left to right seen from outside
        return cls(name, tuple(origin), tuple(x_dir), (0.0, 0.0, 1.0), width, height)

    @classmethod
    def tilted(cls, name, origin, azimuth, tilt, width, height):
        """A rectangle tilted ``tilt`` degrees from horizontal facing ``azimuth``."""
        a, t = np.radians(azimuth), np.radians(tilt)
        normal = np.array([np.sin(t) * np.sin(a), np.sin(t) * np.cos(a), np.cos(t)])
        x_dir = np.cross(np.array([0.0, 0.0, 1.0]), normal)
        if np.linalg.norm(x_dir) < 1e-9:  # horizontal: bottom edge runs east
            x_dir = np.array([1.0, 0.0, 0.0])
        x_dir /= np.linalg.norm(x_dir)
        y_dir = np.cross(normal, x_dir)
        return cls(name, tuple(origin), tuple(x_dir), tuple(y_dir), width, height)


@dataclass(frozen=True)
class PlacedModule:
    name: str
    surface: str
    row: int
    col: int
    points: np.ndarray  # (n_cells, 3)
    normal: np.ndarray  # (3,)


def panelize(
    surface: Surface,
    geometry: ModuleGeometry,
    gap: float = 0.02,
    margin: float = 0.0,
    prefix=None,
):
    """Modules on ``surface`` in rows and columns. Names ``<prefix>R<row>C<col>``."""
    if gap < 0 or margin < 0:
        raise ValueError("gap and margin must be >= 0")
    usable_w = surface.width - 2 * margin
    usable_h = surface.height - 2 * margin
    n_cols = int(np.floor((usable_w + gap) / (geometry.width + gap) + 1e-9))
    n_rows = int(np.floor((usable_h + gap) / (geometry.height + gap) + 1e-9))
    if n_cols < 1 or n_rows < 1:
        raise ValueError(f"surface {surface.name!r} is too small for one module")
    origin = np.asarray(surface.origin, dtype=float)
    x, y = np.asarray(surface.x_dir), np.asarray(surface.y_dir)
    offsets = geometry.cell_offsets()
    prefix = surface.name if prefix is None else prefix
    out = []
    for r in range(n_rows):
        for c in range(n_cols):
            corner = (
                origin
                + (margin + c * (geometry.width + gap)) * x
                + (margin + r * (geometry.height + gap)) * y
            )
            pts = corner + offsets[:, :1] * x + offsets[:, 1:] * y
            out.append(
                PlacedModule(
                    f"{prefix}R{r:02d}C{c:02d}", surface.name, r, c, pts, surface.normal
                )
            )
    return out


def modules_for(
    placed, module_type: str, n_cells: int, first_cell: int = 0
) -> list[Module]:
    """Topology ``Module`` nodes for placed modules, cells numbered in order."""
    return [
        Module(p.name, module_type, first_cell + k * n_cells)
        for k, p in enumerate(placed)
    ]


def make_layout(
    placed, topology: Topology, site: Site | None = None, specs: dict | None = None
) -> Layout:
    """Layout from placed modules and a topology that names them."""
    by_name = {p.name: p for p in placed}
    return Layout(
        topology,
        points={m.name: by_name[m.name].points for m in topology.modules},
        normals={m.name: by_name[m.name].normal for m in topology.modules},
        site=site,
        surfaces={m.name: by_name[m.name].surface for m in topology.modules},
        module_specs={
            k: (v if isinstance(v, ModuleSpec) else ModuleSpec(**v))
            for k, v in (specs or {}).items()
        },
    )
