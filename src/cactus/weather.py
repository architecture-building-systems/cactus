"""Weather files and solar position (plan docs/plans/build-v0.1.md, section 4).

EPW data are hourly values for the hour ending at the stamp, in local standard
time (a fixed UTC offset, no daylight saving). ``read_weather`` keeps that
offset on the index, so every timestamp is time-zone aware (invariant 5), and
moves the stamps to the middle of each hour, where Radiance's ``gendaymtx``
also places the sun.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
import pvlib

from .layout import Site

#: Year given to every row of a typical-year file (months come from different years).
TYPICAL_YEAR = 2023


@dataclass(frozen=True, eq=False)
class Weather:
    """Hourly weather. ``data`` has a time-zone-aware index at mid-hour and
    columns ``temp_air`` (degC), ``wind_speed`` (m/s), ``ghi``, ``dni``,
    ``dhi`` (W/m2) and ``pressure`` (Pa)."""

    data: pd.DataFrame
    site: Site

    def __post_init__(self):
        if self.data.index.tz is None:
            raise ValueError("weather index must be time-zone aware")

    @property
    def times(self) -> pd.DatetimeIndex:
        return self.data.index


def read_weather(path, year: int = TYPICAL_YEAR) -> Weather:
    """Read an EPW file. Raises ``ValueError`` unless it has 8760 hourly rows."""
    data, meta = pvlib.iotools.read_epw(path)
    if len(data) != 8760:
        raise ValueError(f"expected 8760 hourly rows, got {len(data)}")
    offset = float(meta["TZ"])
    tz = _fixed_offset(offset)
    stamps = pd.date_range(f"{year}-01-01 01:00", periods=8760, freq="h", tz=tz)
    frame = data[
        ["temp_air", "wind_speed", "ghi", "dni", "dhi", "atmospheric_pressure"]
    ].copy()
    frame.columns = ["temp_air", "wind_speed", "ghi", "dni", "dhi", "pressure"]
    frame.index = stamps - pd.Timedelta(minutes=30)
    site = Site(
        latitude=float(meta["latitude"]),
        longitude=float(meta["longitude"]),
        elevation=float(meta["altitude"]),
        timezone=tz,
    )
    return Weather(frame, site)


def _fixed_offset(hours: float) -> str:
    """IANA-style fixed-offset name. Note the inverted sign of ``Etc/GMT``."""
    if hours != int(hours):
        sign = "+" if hours >= 0 else "-"
        h, m = divmod(abs(hours) * 60, 60)
        return f"UTC{sign}{int(h):02d}:{int(m):02d}"
    h = int(hours)
    return "UTC" if h == 0 else f"Etc/GMT{-h:+d}"


def solar_position(times: pd.DatetimeIndex, site: Site) -> pd.DataFrame:
    """Apparent zenith and azimuth (degrees). ``times`` must be time-zone aware."""
    if times.tz is None:
        raise ValueError("solar position needs time-zone-aware times (invariant 5)")
    return pvlib.solarposition.get_solarposition(
        times, site.latitude, site.longitude, altitude=site.elevation
    )[["apparent_zenith", "azimuth"]]


def sun_vectors(times: pd.DatetimeIndex, site: Site) -> np.ndarray:
    """Unit vectors towards the sun, shape (n_times, 3), x east, y north, z up."""
    pos = solar_position(times, site)
    zen = np.radians(pos["apparent_zenith"].to_numpy())
    azi = np.radians(pos["azimuth"].to_numpy())
    return np.stack(
        [np.sin(zen) * np.sin(azi), np.sin(zen) * np.cos(azi), np.cos(zen)], axis=1
    )
