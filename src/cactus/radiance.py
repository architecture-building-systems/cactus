"""Annual direct and diffuse irradiance at sensor points with Radiance.

Two daylight-coefficient runs (plan docs/plans/build-v0.1.md, section 7):

* Diffuse (sky and ground, with inter-reflections): ``rfluxmtx`` against a
  Reinhart MF:1 sky (145 patches + ground), multiplied with a sky-only
  ``gendaymtx -s -m 1`` matrix.
* Direct sun: ``rfluxmtx -ab 0`` against a Reinhart MF:6 sky, multiplied with
  a sun-only ``gendaymtx -d -m 6`` matrix. ``-ab 0`` keeps only light that
  reaches a sensor straight from the sun, so the scene's shadows are included
  and reflections are not.

``dctimestep`` combines each pair; ``rmtxop -c 0.265 0.670 0.065`` reduces the
three channels to one value in W/m2. Sensors are the layout's cell centres,
lifted ``offset`` metres along their normals.

Radiance must be installed and on ``PATH`` (or ``radiance_bin`` given).
Nothing here runs Radiance at import time.
"""

import shutil
import subprocess
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .weather import Weather

CHANNEL_WEIGHTS = ("0.265", "0.670", "0.065")
TOOLS = ("oconv", "gendaymtx", "rfluxmtx", "dctimestep", "rmtxop")


def sky_file(divisions: int) -> str:
    """Receiver file for ``rfluxmtx``: ground first, then a Reinhart sky."""
    return (
        "#@rfluxmtx h=u u=Y\n"
        "void glow ground_glow 0 0 4 1 1 1 0\n"
        "ground_glow source ground 0 0 4 0 0 -1 180\n"
        f"#@rfluxmtx h=r{divisions} u=Y\n"
        "void glow sky_glow 0 0 4 1 1 1 0\n"
        "sky_glow source skydome 0 0 4 0 0 1 180\n"
    )


def write_wea(weather: Weather, path) -> Path:
    """Radiance WEA from the weather file: month day hour(centre, LST) DNI DHI.

    Radiance's longitude and time zone are positive west of Greenwich.
    """
    site = weather.site
    offset_h = weather.times[0].utcoffset().total_seconds() / 3600.0
    lines = [
        "place cactus",
        f"latitude {site.latitude:.4f}",
        f"longitude {-site.longitude:.4f}",
        f"time_zone {-15.0 * offset_h:.1f}",
        f"site_elevation {site.elevation:.1f}",
        "weather_data_file_units 1",
    ]
    t = weather.times
    hours = t.hour + t.minute / 60.0
    for m, d, h, dni, dhi in zip(
        t.month, t.day, hours, weather.data["dni"], weather.data["dhi"], strict=True
    ):
        lines.append(f"{m} {d} {h:.3f} {max(dni, 0):.1f} {max(dhi, 0):.1f}")
    path = Path(path)
    path.write_text("\n".join(lines) + "\n")
    return path


def write_sensors(points, normals, path, offset: float = 0.01) -> Path:
    """Sensor file: ``x y z nx ny nz`` per line, points moved ``offset`` m along the normal."""
    points = np.asarray(points, dtype=float)
    normals = np.asarray(normals, dtype=float)
    p = points + offset * normals
    np.savetxt(path, np.hstack([p, normals]), fmt="%.6f")
    return Path(path)


def read_matrix(path) -> np.ndarray:
    """Read an ASCII Radiance matrix (header, blank line, rows of numbers)."""
    text = Path(path).read_text()
    if text.startswith("#?RADIANCE"):
        head, _, body = text.partition("\n\n")
        if not body and "FORMAT=ascii" in head:
            body = ""
    else:
        body = text
    rows = [
        list(map(float, line.split())) for line in body.splitlines() if line.strip()
    ]
    if not rows or len({len(r) for r in rows}) != 1:
        raise ValueError(f"{path}: not a rectangular matrix")
    return np.asarray(rows)


@dataclass(frozen=True)
class RadianceSettings:
    diffuse: tuple = ("-ab", "5", "-ad", "10000", "-lw", "1e-4")
    direct: tuple = ("-ab", "0", "-lw", "1e-4")
    sensor_offset: float = 0.01


def _tool(name, radiance_bin):
    if radiance_bin is not None:
        path = Path(radiance_bin) / name
        if not path.exists():
            raise ValueError(f"Radiance tool {name!r} not found in {radiance_bin}")
        return str(path)
    found = shutil.which(name)
    if found is None:
        raise ValueError(
            f"Radiance tool {name!r} is not on PATH; install Radiance or pass radiance_bin"
        )
    return found


def _run(cmd, stdout_path=None, stdin_path=None):
    with ExitStack() as files:
        stdin = files.enter_context(open(stdin_path, "rb")) if stdin_path else None
        stdout = (
            files.enter_context(open(stdout_path, "wb"))
            if stdout_path
            else subprocess.PIPE
        )
        proc = subprocess.run(
            cmd, stdin=stdin, stdout=stdout, stderr=subprocess.PIPE, check=False
        )
    if proc.returncode != 0:
        raise RuntimeError(
            f"{' '.join(map(str, cmd))} failed: {proc.stderr.decode(errors='replace')}"
        )
    return proc


def commands(
    work, scene_files, n_sensors, settings: RadianceSettings, tool=lambda n: n
):
    """The command sequence, as (argv, stdin file, stdout file) triples."""
    w = Path(work)
    oct_ = w / "scene.oct"
    seq = [([tool("oconv"), *map(str, scene_files)], None, oct_)]
    for kind, div, flags, sky in (
        ("diffuse", 1, settings.diffuse, "-s"),
        ("direct", 6, settings.direct, "-d"),
    ):
        smx = w / f"{kind}.smx"
        dc = w / f"{kind}.dc"
        seq.append(
            (
                [tool("gendaymtx"), "-O1", sky, "-m", str(div), str(w / "sky.wea")],
                None,
                smx,
            )
        )
        seq.append(
            (
                [
                    tool("rfluxmtx"),
                    "-I+",
                    "-y",
                    str(n_sensors),
                    "-faa",
                    *flags,
                    "-",
                    str(w / f"sky{div}.rad"),
                    "-i",
                    str(oct_),
                ],
                w / "sensors.pts",
                dc,
            )
        )
        seq.append(
            ([tool("dctimestep"), "-of", str(dc), str(smx)], None, w / f"{kind}.res")
        )
        seq.append(
            (
                [
                    tool("rmtxop"),
                    "-fa",
                    "-t",
                    "-c",
                    *CHANNEL_WEIGHTS,
                    str(w / f"{kind}.res"),
                ],
                None,
                w / f"{kind}.ill",
            )
        )
    return seq


def annual_irradiance(
    layout,
    weather: Weather,
    scene_files,
    work_dir,
    settings: RadianceSettings | None = None,
    radiance_bin=None,
):
    """Direct and diffuse irradiance (W/m2), each (n_hours, n_cells), at the
    layout's cells. ``scene_files``: Radiance geometry and materials, including
    the PV surfaces themselves and any context."""
    settings = settings or RadianceSettings()
    scene_files = [Path(f) for f in scene_files]
    for f in scene_files:
        if not f.exists():
            raise ValueError(f"scene file not found: {f}")
    tools = {n: _tool(n, radiance_bin) for n in TOOLS}
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    write_wea(weather, work / "sky.wea")
    write_sensors(
        layout.cell_points(),
        layout.cell_normals(),
        work / "sensors.pts",
        settings.sensor_offset,
    )
    for div in (1, 6):
        (work / f"sky{div}.rad").write_text(sky_file(div))
    n = layout.topology.n_cells
    for argv, stdin, stdout in commands(
        work, scene_files, n, settings, tool=tools.__getitem__
    ):
        _run(argv, stdout_path=stdout, stdin_path=stdin)
    out = {}
    for kind in ("diffuse", "direct"):
        m = read_matrix(work / f"{kind}.ill")
        if m.shape != (len(weather.times), n):
            raise ValueError(
                f"{kind}: expected {(len(weather.times), n)} values, got {m.shape}"
            )
        out[kind] = np.maximum(m, 0.0)
    return out["direct"], out["diffuse"]
