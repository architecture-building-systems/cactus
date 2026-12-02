"""Unfold a layout's surfaces into 2D, one plane per surface, for the report map.

Each surface (the ``surface`` name of its modules in the layout) is drawn in
its own plane. Axes, from the surface's mean normal ``n``:

* horizontal ``u = up x n`` (left to right seen from outside, as in
  ``cactus.panelizer.Surface``; east on a south facade). On a horizontal
  surface, where ``up x n`` vanishes, ``u`` points east.
* vertical ``v = n x u`` (up the slope; north on a horizontal surface).

Coordinates are metres, measured from the surface's lowest-left cell centre
minus half a cell. A module is drawn as the rectangle around its cell centres,
widened by half a cell pitch on every side; the pitch along an axis is the
smallest spacing of the module's cell centres along it (or, for a module with
a single row or column of cells, the pitch along the other axis).

Plan: docs/plans/report.md, section 4.2
"""

import numpy as np

#: Largest angle (degrees) between a module normal and its surface's mean normal.
MAX_ANGLE = 5.0
NO_SURFACE = "(no surface)"
_UP = np.array([0.0, 0.0, 1.0])
_EAST = np.array([1.0, 0.0, 0.0])


def surface_axes(normal) -> tuple[np.ndarray, np.ndarray]:
    """``(u, v)`` unit vectors in the plane of a surface with ``normal``."""
    n = np.asarray(normal, dtype=float)
    n = n / np.linalg.norm(n)
    u = np.cross(_UP, n)
    if np.linalg.norm(u) < 1e-6:
        u = _EAST - (_EAST @ n) * n
    u = u / np.linalg.norm(u)
    v = np.cross(n, u)
    return u, v


def _pitch(values, tol=1e-4):
    s = np.sort(values)
    d = np.diff(s)
    d = d[d > tol]
    return float(d.min()) if len(d) else None


def module_rectangle(points_2d) -> np.ndarray:
    """Corners (4, 2) of the rectangle around a module's cell centres (2D)."""
    p = np.asarray(points_2d, dtype=float)
    pu, pv = _pitch(p[:, 0]), _pitch(p[:, 1])
    if pu is None and pv is None:
        raise ValueError("cannot size a module drawn from a single cell")
    pu = pv if pu is None else pu
    pv = pu if pv is None else pv
    lo = p.min(axis=0) - [pu / 2, pv / 2]
    hi = p.max(axis=0) + [pu / 2, pv / 2]
    return np.array([[lo[0], lo[1]], [hi[0], lo[1]], [hi[0], hi[1]], [lo[0], hi[1]]])


def unfold(layout) -> dict:
    """``{surface: [(module_name, polygon (4, 2)), ...]}`` in topology order.

    Modules without a surface name are grouped under ``"(no surface)"``.
    Raises ``ValueError`` if a surface is not planar: a cell normal more than
    ``MAX_ANGLE`` degrees from the surface's mean normal.
    """
    groups: dict[str, list[str]] = {}
    for m in layout.topology.modules:
        groups.setdefault(layout.surfaces.get(m.name) or NO_SURFACE, []).append(m.name)
    out = {}
    for surface, names in groups.items():
        normals = np.concatenate([layout.normals[n] for n in names])
        mean = normals.mean(axis=0)
        if np.linalg.norm(mean) < 1e-9:
            raise ValueError(f"surface {surface!r} is not planar (normals cancel)")
        mean = mean / np.linalg.norm(mean)
        worst = np.degrees(np.arccos(np.clip(normals @ mean, -1.0, 1.0))).max()
        if worst > MAX_ANGLE:
            raise ValueError(
                f"surface {surface!r} is not planar: a normal is {worst:.1f} degrees "
                f"from the mean (limit {MAX_ANGLE})"
            )
        u, v = surface_axes(mean)
        rects = []
        for name in names:
            p = layout.points[name]
            rects.append((name, module_rectangle(np.stack([p @ u, p @ v], axis=1))))
        origin = np.min([r.min(axis=0) for _, r in rects], axis=0)
        out[surface] = [(name, r - origin) for name, r in rects]
    return out
