"""Grid carbon intensity files (plan docs/plans/report-maps.md, 3.1).

``read_intensity(path, weather)`` returns kgCO2e per kWh for each of the 8760
hours of the weather year (local standard time) and a dict describing the file.

Files are CSV with a header row; values are always grams CO2e per kWh.

* hourly: a timestamp column whose header contains "UTC" (``dd.mm.yyyy HH:MM``
  or ISO 8601) and the values. If there are several numeric columns (an
  Electricity Maps export), the one whose header contains "(LCA)" is used.
  A leap-year file (8784 rows) loses 29 February. The values are shifted from
  UTC to the weather's standard time by rolling the year: in Zurich (UTC+1)
  local hour 0 of 1 January takes the file's last row.
* monthly: 12 rows of (month, value).
* annual: one row with one value.

The year of the grid data and of the weather (a typical year) differ; the
report says so.
"""

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

HOURS = 8760


def _sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _offset_hours(weather) -> int:
    offset = weather.times[0].utcoffset()
    if offset is None:
        raise ValueError("weather times must be time-zone aware")
    hours = offset.total_seconds() / 3600
    if hours != int(hours):
        raise ValueError(f"weather UTC offset {hours} h is not whole hours")
    return int(hours)


def _numeric_columns(frame: pd.DataFrame) -> list[str]:
    out = []
    for col in frame.columns:
        values = pd.to_numeric(frame[col], errors="coerce")
        if values.notna().all():
            out.append(col)
    return out


def _value_column(frame: pd.DataFrame, path) -> str:
    numeric = _numeric_columns(frame)
    if len(numeric) == 1:
        return numeric[0]
    lca = [c for c in numeric if "(LCA)" in str(c)]
    if len(lca) == 1:
        return lca[0]
    raise ValueError(
        f"{path}: cannot tell which column holds the carbon intensity "
        f"(numeric columns {numeric}); give one value column or an '(LCA)' column"
    )


def _parse_times(series: pd.Series, path) -> pd.DatetimeIndex:
    text = series.astype(str).str.strip()
    times = pd.to_datetime(text, format="%d.%m.%Y %H:%M", errors="coerce")
    if times.isna().any():
        times = pd.to_datetime(text, errors="coerce", utc=True).dt.tz_localize(None)
    if times.isna().any():
        raise ValueError(f"{path}: cannot read the timestamps")
    return pd.DatetimeIndex(times)


def read_intensity(path, weather) -> tuple[np.ndarray, dict]:
    """Carbon intensity (kgCO2e/kWh) for every hour of the weather year.

    Raises ``ValueError`` for a file that is not hourly (8760 or 8784 rows,
    UTC timestamps), monthly (12 rows) or annual (1 row).
    """
    path = Path(path)
    frame = pd.read_csv(path, encoding="utf-8-sig")
    frame.columns = [str(c).strip() for c in frame.columns]
    n = len(frame)
    info = {"file": path.name, "sha256": _sha256(path), "offset_hours": 0}
    if n == 1:
        column = _value_column(frame, path)
        values = np.full(HOURS, float(frame[column].iloc[0]))
        info["resolution"] = "annual"
    elif n == 12:
        column = _value_column(frame.iloc[:, 1:], path)
        monthly = pd.to_numeric(frame[column]).to_numpy(dtype=float)
        months = pd.date_range("2023-01-01", periods=HOURS, freq="h").month.to_numpy()
        values = monthly[months - 1]
        info["resolution"] = "monthly"
    elif n in (HOURS, HOURS + 24):
        time_cols = [c for c in frame.columns if "UTC" in c]
        if len(time_cols) != 1:
            raise ValueError(
                f"{path}: hourly carbon files need one timestamp column with 'UTC' "
                "in its header"
            )
        times = _parse_times(frame[time_cols[0]], path)
        rest = frame.drop(columns=time_cols)
        column = _value_column(rest, path)
        series = pd.Series(
            pd.to_numeric(rest[column]).to_numpy(dtype=float), index=times
        )
        series = series.sort_index()
        series = series[~((series.index.month == 2) & (series.index.day == 29))]
        if len(series) != HOURS:
            raise ValueError(
                f"{path}: {len(series)} hours after dropping 29 February, need {HOURS}"
            )
        steps = np.diff(series.index.to_numpy()).astype("timedelta64[h]").astype(int)
        feb = (series.index[:-1].month == 2) & (series.index[:-1].day == 28)
        bad = (steps != 1) & ~(feb & (steps == 25))
        if bad.any():
            raise ValueError(f"{path}: the hourly timestamps are not consecutive")
        info["offset_hours"] = _offset_hours(weather)
        values = np.roll(series.to_numpy(), info["offset_hours"])
        info["resolution"] = "hourly"
    else:
        raise ValueError(
            f"{path}: {n} rows; carbon files are hourly (8760, or 8784 in a leap "
            "year), monthly (12) or annual (1)"
        )
    if np.any(~np.isfinite(values)) or np.any(values < 0):
        raise ValueError(f"{path}: carbon intensities must be finite and >= 0")
    values = values / 1000.0  # g/kWh to kg/kWh
    info["column"] = column
    info["mean_kg_per_kwh"] = float(values.mean())
    return values, info
