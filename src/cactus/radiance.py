"""Annual direct and diffuse irradiance at cells with Radiance (ADR-007).

The method is the two-phase DDS (Bourgeois, Reinhart and Ward 2008, as set out
in Subramaniam's matrix tutorial, appendix B.2, and as used by IPV_Workbench):

    total = C_dc S  -  C_dcd S_d  +  sun

* ``C_dc S``: ``rfluxmtx -ab 5`` on the scene against a Reinhart MF:1 sky,
  times the full sky (sun included) from ``gendaymtx -m 1``. Everything that
  reaches the cell, sun and sky, direct and reflected, with the sun smeared
  over sky patches.
* ``C_dcd S_d``: ``rfluxmtx -ab 1`` on the scene made black, times the
  sun-only ``gendaymtx -d -m 1``. The direct sun inside ``C_dc S``, smeared
  the same way, so that subtracting it leaves sky light plus all reflections.
  With point sensors (``-I+``) light from a ``glow`` sky reaches a sensor only
  through ambient samples, so this pass needs ``-ab 1``; ``-ab 0`` gives zero
  (it works only with a surface sender, as in the 3- and 5-phase daylight
  matrix).
* ``sun``: the direct sun at its true position, with sharp shadows. Two ways:

  - ``trace`` (default for opaque scenes): one ray per lit cell and hour from
    the cell towards the sun (pvlib position, the same one used for angular
    loss), ``rtrace -ab 0`` against the black scene under a uniform ``glow``
    sky. A ray that escapes scores 1, a blocked one 0. Direct = DNI x cos(angle
    of incidence) x visibility.
  - ``dds``: sun coefficients for 5185 ``light`` suns (Reinhart MF:6 patch
    centres, 0.533 degree discs) with ``rcontrib`` on the black scene, times
    ``gendaymtx -5 0.533 -d -m 6``. Needed when the scene has transmitting
    materials (glass, ``trans``, BSDF ...), which a visibility ray cannot
    weight correctly.

  ``auto`` uses ``trace`` unless the scene files contain a transmitting
  material or a ``!`` command (which cannot be inspected), then ``dds``.

CACTUS returns ``direct = sun`` and ``diffuse = C_dc S - C_dcd S_d``, because
angular loss is applied to the two separately. Noise can make the difference
slightly negative; such values are set to 0 and the amount is reported in
``radiance.json`` in the work folder, with the method and the timings.

``rmtxop -c 0.265 0.670 0.065`` reduces three channels to W/m2. Sensors are
the layout's cell centres, lifted ``sensor_offset`` metres along their normals.
Radiance must be installed and on ``PATH`` (or ``radiance_bin`` given).
Nothing here runs Radiance at import time.
"""

import json
import os
import re
import shutil
import subprocess
import time
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from .weather import Weather, sun_vectors

CHANNEL_WEIGHTS = ("0.265", "0.670", "0.065")
TOOLS = ("oconv", "xform", "gendaymtx", "rfluxmtx", "dctimestep", "rmtxop", "rtrace")
DDS_TOOLS = ("cnt", "rcalc", "rcontrib")
SUN_METHODS = ("auto", "trace", "dds")
N_SUNS = 5185  # Reinhart MF:6, 144 * 36 + 1

# Material types that transmit light. A visibility ray cannot weight them.
TRANSMITTING = frozenset(
    [
        "glass",
        "dielectric",
        "interface",
        "trans",
        "trans2",
        "transfunc",
        "transdata",
        "BSDF",
        "aBSDF",
        "mist",
        "prism1",
        "prism2",
    ]
)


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


VISIBILITY_SKY = (
    "void glow vis_sky 0 0 4 1 1 1 0\nvis_sky source vis_dome 0 0 4 0 0 1 360\n"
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


def sensor_points(points, normals, offset: float = 0.01) -> np.ndarray:
    """Cell centres lifted ``offset`` m along their normals."""
    return np.asarray(points, dtype=float) + offset * np.asarray(normals, dtype=float)


def write_sensors(points, normals, path, offset: float = 0.01) -> Path:
    """Sensor file: ``x y z nx ny nz`` per line, points moved ``offset`` m along the normal."""
    normals = np.asarray(normals, dtype=float)
    p = sensor_points(points, normals, offset)
    np.savetxt(path, np.hstack([p, normals]), fmt="%.6f")
    return Path(path)


def black_scene(scene_files, path) -> Path:
    """A scene file that makes every surface of ``scene_files`` black."""
    lines = ["void plastic cactus_black 0 0 5 0 0 0 0 0"]
    lines += [f"!xform -m cactus_black {Path(f).resolve()}" for f in scene_files]
    path = Path(path)
    path.write_text("\n".join(lines) + "\n")
    return path


def transmitting_materials(scene_files) -> list[str]:
    """Reasons the traced sun cannot be used: transmitting material types found
    in the scene files, or ``!`` commands whose output cannot be inspected."""
    found = []
    for f in scene_files:
        for line in Path(f).read_text().splitlines():
            line = line.strip()
            if line.startswith("!"):
                found.append(f"{Path(f).name}: command {line[:40]!r}")
                continue
            if not line or line.startswith("#"):
                continue
            words = line.split()
            # a primitive starts "modifier type identifier"
            if len(words) >= 3 and words[1] in TRANSMITTING:
                found.append(f"{Path(f).name}: {words[1]} {words[2]}")
    return found


def write_matrix(path, values) -> Path:
    """Write a float32 Radiance matrix (header + binary); used in tests."""
    values = np.asarray(values, dtype=np.float32)
    head = (
        "#?RADIANCE\n"
        f"NROWS={values.shape[0]}\nNCOLS={values.shape[1]}\nNCOMP=1\n"
        "FORMAT=float\n\n"
    )
    path = Path(path)
    path.write_bytes(head.encode() + values.tobytes())
    return path


def read_matrix(path) -> np.ndarray:
    """Read a Radiance matrix: ASCII, or binary float/double with a header.
    Returns (NROWS, NCOLS * NCOMP) values."""
    raw = Path(path).read_bytes()
    head, body = "", raw
    if raw.startswith(b"#?RADIANCE"):
        cut = raw.find(b"\n\n")
        if cut < 0:
            raise ValueError(f"{path}: header has no end")
        head, body = raw[:cut].decode(errors="replace"), raw[cut + 2 :]
    fields = dict(re.findall(r"^(\w+)=\s*(\S+)", head, flags=re.MULTILINE))
    fmt = fields.get("FORMAT", "ascii")
    if fmt in ("float", "double"):
        dtype = np.dtype(np.float32 if fmt == "float" else np.float64)
        order = fields.get("BYTEORDER")
        if order is not None:
            dtype = dtype.newbyteorder(
                "<" if order.lower().startswith("little") else ">"
            )
        values = np.frombuffer(body, dtype=dtype)
        nrows = int(fields.get("NROWS", 0))
        if nrows <= 0 or values.size % nrows:
            raise ValueError(f"{path}: {values.size} values do not fill {nrows} rows")
        return values.reshape(nrows, -1).astype(float)
    rows = [
        list(map(float, line.split()))
        for line in body.decode().splitlines()
        if line.strip()
    ]
    if not rows or len({len(r) for r in rows}) != 1:
        raise ValueError(f"{path}: not a rectangular matrix")
    return np.asarray(rows)


@dataclass(frozen=True)
class RadianceSettings:
    """Ray-tracing settings. ``total``: C_dc (scene, all bounces). ``direct_sky``:
    C_dcd (black scene; needs ``-ab 1``). ``sun_dds``: sun coefficients when the
    sun method is ``dds``. ``sun_method``: ``auto``, ``trace`` or ``dds``.
    ``processes``: Radiance's ``-n`` (not on Windows)."""

    total: tuple = ("-ab", "5", "-ad", "10000", "-lw", "1e-4")
    direct_sky: tuple = ("-ab", "1", "-ad", "10000", "-lw", "1e-4")
    sun_dds: tuple = (
        "-ab",
        "1",
        "-ad",
        "256",
        "-lw",
        "1e-3",
        "-dc",
        "1",
        "-dt",
        "0",
        "-dj",
        "0",
    )
    sun_method: str = "auto"
    sensor_offset: float = 0.01
    processes: int = 1
    rays_per_call: int = 4_000_000

    def __post_init__(self):
        if self.sun_method not in SUN_METHODS:
            raise ValueError(
                f"sun_method must be one of {SUN_METHODS}, got {self.sun_method!r}"
            )
        if (
            "-ab" in self.direct_sky
            and self.direct_sky[self.direct_sky.index("-ab") + 1] == "0"
        ):
            raise ValueError(
                "direct_sky needs -ab 1 or more: with point sensors -ab 0 gives zero"
            )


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


def _environment(radiance_bin):
    """Environment for Radiance: ``radiance_bin`` first on PATH (``oconv`` runs
    ``!xform``), and RAYPATH to its ``lib`` folder for the ``.cal`` files."""
    env = dict(os.environ)
    if radiance_bin is not None:
        env["PATH"] = str(radiance_bin) + os.pathsep + env.get("PATH", "")
        lib = Path(radiance_bin).parent / "lib"
        if lib.is_dir():
            env["RAYPATH"] = os.pathsep.join(
                [".", str(lib), env.get("RAYPATH", "")]
            ).rstrip(os.pathsep)
    return env


def _run(cmd, stdout_path=None, stdin_path=None, input_bytes=None, env=None):
    """Run one tool. Output goes to ``stdout_path`` or is returned as bytes."""
    with ExitStack() as files:
        stdin = files.enter_context(open(stdin_path, "rb")) if stdin_path else None
        stdout = (
            files.enter_context(open(stdout_path, "wb"))
            if stdout_path
            else subprocess.PIPE
        )
        proc = subprocess.run(
            cmd,
            stdin=stdin,
            input=input_bytes,
            stdout=stdout,
            stderr=subprocess.PIPE,
            check=False,
            env=env,
        )
    if proc.returncode != 0:
        raise RuntimeError(
            f"{' '.join(map(str, cmd))} failed: {proc.stderr.decode(errors='replace')}"
        )
    return proc.stdout if stdout_path is None else None


def _n(settings):
    return ["-n", str(settings.processes)] if settings.processes > 1 else []


def diffuse_commands(work, n_sensors, settings: RadianceSettings, tool=lambda n: n):
    """C_dc S and C_dcd S_d, as (argv, stdin file, stdout file) triples. Expects
    ``scene.oct``, ``black.oct``, ``sky.wea``, ``sky1.rad`` and ``sensors.pts`` in ``work``."""
    w = Path(work)
    seq = []
    for kind, octree, flags, sky in (
        ("total", "scene.oct", settings.total, []),
        ("direct_sky", "black.oct", settings.direct_sky, ["-d"]),
    ):
        seq += [
            (
                [tool("gendaymtx"), "-O1", *sky, "-m", "1", "-of", str(w / "sky.wea")],
                None,
                w / f"{kind}.smx",
            ),
            (
                [
                    tool("rfluxmtx"),
                    "-I+",
                    "-y",
                    str(n_sensors),
                    "-faf",
                    *_n(settings),
                    *flags,
                    "-",
                    str(w / "sky1.rad"),
                    "-i",
                    str(w / octree),
                ],
                w / "sensors.pts",
                w / f"{kind}.dc",
            ),
            (
                [
                    tool("dctimestep"),
                    "-of",
                    str(w / f"{kind}.dc"),
                    str(w / f"{kind}.smx"),
                ],
                None,
                w / f"{kind}.res",
            ),
            (
                [
                    tool("rmtxop"),
                    "-ff",
                    "-t",
                    "-c",
                    *CHANNEL_WEIGHTS,
                    str(w / f"{kind}.res"),
                ],
                None,
                w / f"{kind}.ill",
            ),
        ]
    return seq


def dds_sun_commands(work, n_sensors, settings: RadianceSettings, tool=lambda n: n):
    """Sun coefficients for 5185 suns (Subramaniam appendix B.2). Expects
    ``black.rad`` (and the scene files it names), ``sky.wea``, ``sensors.pts``."""
    w = Path(work)
    return [
        ([tool("cnt"), str(N_SUNS)], None, w / "sun_index.txt"),
        (
            [
                tool("rcalc"),
                "-e",
                "MF:6",
                "-f",
                "reinsrc.cal",
                "-e",
                "Rbin=recno",
                "-o",
                "solar source sun 0 0 4 ${Dx} ${Dy} ${Dz} 0.533",
            ],
            w / "sun_index.txt",
            w / "sun_sources.rad",
        ),
        (
            [tool("oconv"), "-f", str(w / "black.rad"), str(w / "suns.rad")],
            None,
            w / "sun.oct",
        ),
        (
            [
                tool("rcontrib"),
                "-I+",
                "-y",
                str(n_sensors),
                *_n(settings),
                *settings.sun_dds,
                "-faf",
                "-e",
                "MF:6",
                "-f",
                "reinhart.cal",
                "-b",
                "rbin",
                "-bn",
                "Nrbins",
                "-m",
                "solar",
                str(w / "sun.oct"),
            ],
            w / "sensors.pts",
            w / "sun.dc",
        ),
        (
            [
                tool("gendaymtx"),
                "-O1",
                "-5",
                "0.533",
                "-d",
                "-m",
                "6",
                "-of",
                str(w / "sky.wea"),
            ],
            None,
            w / "sun.smx",
        ),
        (
            [tool("dctimestep"), "-of", str(w / "sun.dc"), str(w / "sun.smx")],
            None,
            w / "sun.res",
        ),
        (
            [tool("rmtxop"), "-ff", "-t", "-c", *CHANNEL_WEIGHTS, str(w / "sun.res")],
            None,
            w / "sun.ill",
        ),
    ]


def traced_sun(
    points,
    normals,
    sun,
    dni,
    octree,
    settings: RadianceSettings,
    tool=lambda n: n,
    env=None,
):
    """Direct sun in the plane of each cell, (n_times, n_cells) W/m2:
    DNI x cos(angle of incidence) x visibility of the sun from the cell.

    ``sun``: unit vectors (n_times, 3); ``octree``: the black scene under a
    uniform glow sky, so a ray scores 1 if it escapes and 0 if blocked."""
    origins = sensor_points(points, normals, settings.sensor_offset)
    sun = np.asarray(sun, dtype=float)
    dni = np.asarray(dni, dtype=float)
    cos = sun @ np.asarray(normals, dtype=float).T
    out = np.zeros(cos.shape, dtype=np.float32)
    lit = np.flatnonzero((dni > 0) & (sun[:, 2] > 0))
    facing = (cos[lit] > 0).sum(axis=1)
    argv = [
        tool("rtrace"),
        *_n(settings),
        "-h",
        "-ff",
        "-ov",
        "-ab",
        "0",
        "-dt",
        "0",
        str(octree),
    ]
    start = 0
    while start < len(lit):  # blocks of whole hours, at most rays_per_call rays each
        stop = start + 1
        while (
            stop < len(lit) and facing[start : stop + 1].sum() <= settings.rays_per_call
        ):
            stop += 1
        hours = lit[start:stop]
        hh, cc = np.nonzero(cos[hours] > 0)
        if len(hh):
            rays = np.hstack([origins[cc], sun[hours][hh]]).astype(np.float32)
            raw = _run(argv, input_bytes=rays.tobytes(), env=env)
            vis = np.frombuffer(raw, dtype=np.float32)
            if vis.size != 3 * len(rays):
                raise RuntimeError(
                    f"rtrace returned {vis.size} values for {len(rays)} rays"
                )
            out[hours[hh], cc] = dni[hours[hh]] * cos[hours[hh], cc] * vis[0::3]
        start = stop
    return out.astype(float)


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
    the PV surfaces themselves and any context. Writes ``radiance.json`` (method,
    timings, clipped negatives) into ``work_dir``."""
    settings = settings or RadianceSettings()
    scene_files = [Path(f).resolve() for f in scene_files]
    for f in scene_files:
        if not f.exists():
            raise ValueError(f"scene file not found: {f}")
    reasons = transmitting_materials(scene_files)
    method = settings.sun_method
    if method == "auto":
        method = "dds" if reasons else "trace"
    elif method == "trace" and reasons:
        raise ValueError(
            "sun_method 'trace' cannot weight transmitting materials; use 'dds' or 'auto': "
            + "; ".join(reasons[:5])
        )
    names = TOOLS + (DDS_TOOLS if method == "dds" else ())
    tools = {n: _tool(n, radiance_bin) for n in names}
    tool = tools.__getitem__
    env = _environment(radiance_bin)

    def run(argv, stdout_path=None, stdin_path=None):
        return _run(argv, stdout_path=stdout_path, stdin_path=stdin_path, env=env)

    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    timings = {}
    t0 = time.time()
    write_wea(weather, work / "sky.wea")
    points, normals = layout.cell_points(), layout.cell_normals()
    write_sensors(points, normals, work / "sensors.pts", settings.sensor_offset)
    (work / "sky1.rad").write_text(sky_file(1))
    (work / "visibility_sky.rad").write_text(VISIBILITY_SKY)
    black_scene(scene_files, work / "black.rad")
    run([tool("oconv"), *map(str, scene_files)], stdout_path=work / "scene.oct")
    run([tool("oconv"), str(work / "black.rad")], stdout_path=work / "black.oct")
    n = layout.topology.n_cells
    for argv, stdin, stdout in diffuse_commands(work, n, settings, tool):
        run(argv, stdout_path=stdout, stdin_path=stdin)
    timings["diffuse_s"] = round(time.time() - t0, 1)

    t1 = time.time()
    if method == "trace":
        run(
            [tool("oconv"), str(work / "black.rad"), str(work / "visibility_sky.rad")],
            stdout_path=work / "visibility.oct",
        )
        site = layout.site or weather.site
        direct = traced_sun(
            points,
            normals,
            sun_vectors(weather.times, site),
            weather.data["dni"].to_numpy(),
            work / "visibility.oct",
            settings,
            tool,
            env,
        )
    else:
        for argv, stdin, stdout in dds_sun_commands(work, n, settings, tool):
            run(argv, stdout_path=stdout, stdin_path=stdin)
            if stdout.name == "sun_sources.rad":
                text = "void light solar 0 0 3 1e6 1e6 1e6\n" + stdout.read_text()
                (work / "suns.rad").write_text(text)
        direct = _checked(read_matrix(work / "sun.ill"), weather, n, "sun")
    timings["sun_s"] = round(time.time() - t1, 1)

    total = _checked(read_matrix(work / "total.ill"), weather, n, "total")
    direct_sky = _checked(
        read_matrix(work / "direct_sky.ill"), weather, n, "direct_sky"
    )
    diffuse = total - direct_sky
    negative = diffuse < 0
    report = {
        "method": "two-phase DDS",
        "sun_method": method,
        "sun_method_reasons": reasons,
        "settings": asdict(settings),
        "timings": timings,
        "clipped": {
            "values": int(negative.sum()),
            "share_of_values": float(negative.mean()),
            "wh_per_m2": float(-diffuse[negative].sum()),
            "share_of_diffuse": float(
                -diffuse[negative].sum() / max(diffuse[~negative].sum(), 1e-12)
            ),
        },
        "direct_negative_clipped": int((direct < 0).sum()),
    }
    (work / "radiance.json").write_text(json.dumps(report, indent=1))
    return np.maximum(direct, 0.0), np.maximum(diffuse, 0.0)


def _checked(m, weather, n, kind):
    if m.shape != (len(weather.times), n):
        raise ValueError(
            f"{kind}: expected {(len(weather.times), n)} values, got {m.shape}"
        )
    return m
