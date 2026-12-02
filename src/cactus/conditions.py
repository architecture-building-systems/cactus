"""Cell conditions for each time step: effective irradiance and temperature.

From irradiance at sensor points (Radiance results, split into direct sun and
diffuse) to every cell:

1. Each cell takes the values of its nearest sensor (KD-tree), or the mean of
   its ``k`` nearest.
2. Angular loss of the front cover (Martin-Ruiz): the direct part at the
   sun's angle of incidence on the cell's normal, the diffuse part with the
   isotropic sky factor for the cell's tilt.
3. Cell temperature from the effective irradiance and air temperature (Ross
   model with the module type's NOCT). Temperatures are used as computed; no
   lookup range is involved (invariant 6).

Plan: docs/plans/build-v0.1.md, section 4
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
import pvlib
from scipy.spatial import cKDTree

from .weather import Weather, sun_vectors


@dataclass(frozen=True, eq=False)
class CellConditions:
    """``irradiance`` and ``temperature`` of shape (n_times, n_cells)."""

    times: pd.DatetimeIndex
    irradiance: np.ndarray
    temperature: np.ndarray

    def __post_init__(self):
        n = len(self.times)
        if self.irradiance.ndim != 2 or self.irradiance.shape[0] != n:
            raise ValueError("irradiance must be (n_times, n_cells)")
        if self.temperature.shape != self.irradiance.shape:
            raise ValueError("temperature must have the same shape as irradiance")
        if np.any(self.irradiance < 0) or not np.all(np.isfinite(self.irradiance)):
            raise ValueError("irradiance must be finite and non-negative")
        if not np.all(np.isfinite(self.temperature)):
            raise ValueError("temperature must be finite")

    @property
    def n_cells(self) -> int:
        return self.irradiance.shape[1]

    def select(self, mask) -> "CellConditions":
        return CellConditions(
            self.times[mask], self.irradiance[mask], self.temperature[mask]
        )


def nearest_sensors(
    cell_points, sensor_points, k: int = 1, max_distance: float | None = None
):
    """Indices (n_cells, k) of the ``k`` nearest sensors of each cell.

    Raises ``ValueError`` if a cell's nearest sensor is farther than
    ``max_distance`` (m): the sensor grid does not cover that cell.
    """
    cell_points = np.asarray(cell_points, dtype=float)
    sensor_points = np.asarray(sensor_points, dtype=float)
    if sensor_points.ndim != 2 or sensor_points.shape[1] != 3 or len(sensor_points) < k:
        raise ValueError("sensor_points must be (n_sensors, 3) with at least k rows")
    dist, idx = cKDTree(sensor_points).query(cell_points, k=k)
    dist = np.asarray(dist).reshape(len(cell_points), k)
    idx = np.asarray(idx).reshape(len(cell_points), k)
    if max_distance is not None and np.any(dist[:, 0] > max_distance):
        worst = int(np.argmax(dist[:, 0]))
        raise ValueError(
            f"cell {worst} is {dist[worst, 0]:.3f} m from the nearest sensor "
            f"(max_distance {max_distance} m)"
        )
    return idx


def sensors_to_cells(values, index):
    """Sensor values (n_times, n_sensors) to cells (n_times, n_cells): mean over ``k``."""
    values = np.asarray(values)
    return values[:, index].mean(axis=2)


def angle_of_incidence_cos(normals, sun) -> np.ndarray:
    """cos(angle of incidence), shape (n_times, n_cells). ``sun`` is (n_times, 3)."""
    return sun @ np.asarray(normals).T


def effective_irradiance(direct, diffuse, normals, sun, a_r=0.17) -> np.ndarray:
    """Irradiance reaching the cells after the front cover's angular loss (W/m2).

    ``direct``, ``diffuse``: (n_times, n_cells) in the plane of each cell.
    ``a_r``: Martin-Ruiz coefficient, scalar or one per cell.
    """
    normals = np.asarray(normals, dtype=float)
    a_r = np.broadcast_to(np.asarray(a_r, dtype=float), (normals.shape[0],))
    cos_aoi = np.clip(angle_of_incidence_cos(normals, sun), -1.0, 1.0)
    aoi = np.degrees(np.arccos(cos_aoi))
    iam_direct = np.where(
        aoi < 90.0, pvlib.iam.martin_ruiz(np.minimum(aoi, 89.999), a_r), 0.0
    )
    tilt = np.degrees(np.arccos(np.clip(normals[:, 2], -1.0, 1.0)))
    iam_sky = np.empty(normals.shape[0])
    pairs, inverse = np.unique(
        np.stack([tilt.round(6), a_r]), axis=1, return_inverse=True
    )
    for k in range(pairs.shape[1]):  # few distinct (tilt, a_r) pairs per layout
        iam_sky[inverse.ravel() == k] = float(
            pvlib.iam.martin_ruiz_diffuse(pairs[0, k], pairs[1, k])["sky"]
        )
    out = np.asarray(direct) * iam_direct + np.asarray(diffuse) * iam_sky[None, :]
    return np.maximum(out, 0.0)


def cell_temperature(effective, temp_air, noct) -> np.ndarray:
    """Ross model: T_cell = T_air + (NOCT - 20) / 800 * G (degC).

    ``effective`` (n_times, n_cells); ``temp_air`` (n_times,); ``noct`` scalar
    or one per cell.
    """
    noct = np.asarray(noct, dtype=float)
    return (
        np.asarray(temp_air, dtype=float)[:, None] + (noct - 20.0) / 800.0 * effective
    )


def conditions_from_sensors(
    layout,
    weather: Weather,
    sensor_points,
    direct,
    diffuse,
    k: int = 1,
    max_distance: float | None = 0.5,
    hours=None,
) -> CellConditions:
    """Cell conditions from irradiance at sensor points.

    ``sensor_points=None``: ``direct`` and ``diffuse`` already have one column
    per cell in solve order (the output of ``cactus.radiance.annual_irradiance``).

    ``direct`` and ``diffuse``: (8760, n_sensors) W/m2, rows aligned with the
    weather file. ``hours``: optional row selection (indices or boolean mask).
    """
    direct = np.asarray(direct, dtype=float)
    diffuse = np.asarray(diffuse, dtype=float)
    if direct.shape != diffuse.shape or direct.shape[0] != len(weather.times):
        raise ValueError(
            "direct and diffuse must both be (n_hours of the weather file, n_sensors)"
        )
    rows = (
        np.arange(len(weather.times))
        if hours is None
        else np.arange(len(weather.times))[hours]
    )
    if (
        sensor_points is None
    ):  # values are already one per cell (e.g. from cactus.radiance)
        if direct.shape[1] != layout.topology.n_cells:
            raise ValueError(
                "without sensor_points, direct and diffuse need one column per cell"
            )
        idx = np.arange(layout.topology.n_cells)[:, None]
    else:
        idx = nearest_sensors(layout.cell_points(), sensor_points, k, max_distance)
    times = weather.times[rows]
    site = layout.site or weather.site
    sun = sun_vectors(times, site)
    normals = layout.cell_normals()
    eff = effective_irradiance(
        sensors_to_cells(direct[rows], idx),
        sensors_to_cells(diffuse[rows], idx),
        normals,
        sun,
        layout.cell_spec("iam_a_r"),
    )
    temp = cell_temperature(
        eff, weather.data["temp_air"].to_numpy()[rows], layout.cell_spec("noct")
    )
    return CellConditions(times, eff, temp)


def conditions_unshaded(
    layout, weather: Weather, albedo: float = 0.2, hours=None
) -> CellConditions:
    """Cell conditions without shading, from the weather file alone.

    Direct: DNI times cos(angle of incidence) on each cell's normal. Diffuse:
    isotropic sky, DHI (1 + cos tilt) / 2, plus ground-reflected GHI albedo
    (1 - cos tilt) / 2. For quick design feedback and checks; context
    buildings and self-shading need Radiance results
    (``conditions_from_sensors``).
    """
    if not 0 <= albedo <= 1:
        raise ValueError(f"albedo must be between 0 and 1, got {albedo}")
    rows = (
        np.arange(len(weather.times))
        if hours is None
        else np.arange(len(weather.times))[hours]
    )
    times = weather.times[rows]
    sun = sun_vectors(times, layout.site or weather.site)
    normals = layout.cell_normals()
    w = weather.data.iloc[rows]
    cos_aoi = angle_of_incidence_cos(normals, sun)
    direct = w["dni"].to_numpy()[:, None] * np.maximum(cos_aoi, 0.0)
    cos_tilt = normals[:, 2][None, :]
    diffuse = (
        w["dhi"].to_numpy()[:, None] * (1 + cos_tilt) / 2
        + w["ghi"].to_numpy()[:, None] * albedo * (1 - cos_tilt) / 2
    )
    eff = effective_irradiance(
        direct, diffuse, normals, sun, layout.cell_spec("iam_a_r")
    )
    temp = cell_temperature(eff, w["temp_air"].to_numpy(), layout.cell_spec("noct"))
    return CellConditions(times, eff, temp)
