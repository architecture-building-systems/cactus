# Zurich street canyon: results

Run 2026-12-01 on Justin's Mac: `zrh.epw` (Zurich-Kloten), every day of the year, Radiance at `/usr/local/radiance`, two-phase DDS with traced sun (ADR-007), default settings (`-ab 5 -ad 10000 -lw 1e-4`), 6 processes. 144 TeraSlate modules (110 Wp, 24 cells), 15.86 kWp, 3456 cells. Inverter efficiency 0.97, optimiser 0.985. Unshaded = the same layout with the weather file alone (isotropic sky, ground albedo 0.2, no context).

Run time: Radiance 20 s (diffuse 16 s, sun 4 s); electrical solve for a full year 35 to 77 s per wiring with 6 workers.

## Annual energy

| Wiring | Shaded kWh | kWh/kWp | vs central | Unshaded kWh | vs central | Shading loss |
|---|---|---|---|---|---|---|
| Central inverter, 12 strings of 12 in parallel | 10,031 | 632 | | 16,263 | | 38.3 % |
| One MPPT per string | 10,339 | 652 | +3.1 % | 16,286 | +0.1 % | 36.5 % |
| Optimiser per module, one inverter | 11,038 | 696 | +10.0 % | 16,041 | -1.4 % | 31.2 % |

Without shading the optimisers lose: their 1.5 % conversion loss is more than the mismatch they remove. In the canyon they gain 10 %, mostly on the facade, where the balcony parapets and the neighbour shade modules of the same string unevenly.

## By surface (module-level energy before optimiser and inverter losses)

| Surface | Irradiance kWh/m2a (direct + diffuse) | kWh per module, min to max | Total kWh | Share of unshaded |
|---|---|---|---|---|
| Roof, 48 modules, 10 degrees | 833 + 495 | 137.6 to 139.3 | 6,648 | 100 % |
| Facade floor 4 | 428 + 318 | 68.3 to 80.8 | 1,784 | 71 % |
| Facade floor 3 | 289 + 249 | 47.6 to 58.8 | 1,226 | 48 % |
| Facade floor 2 | 237 + 218 | 37.6 to 51.1 | 1,021 | 40 % |
| Facade floor 1 | 197 + 197 | 30.8 to 45.9 | 874 | 35 % |

The roof makes 58 % of the energy with a third of the modules. A floor-1 facade module makes about a quarter of a roof module; the spread within a floor comes from the parapets.

## Monthly energy, central inverter (kWh)

| | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Shaded | 296 | 480 | 1121 | 1300 | 1142 | 1107 | 1139 | 1117 | 1169 | 609 | 317 | 233 |
| Unshaded | 936 | 1089 | 1634 | 1690 | 1622 | 1536 | 1596 | 1597 | 1462 | 1225 | 994 | 881 |

From October to February the low sun stays below the neighbour's roofline as seen from floors 1 to 3 (and from floor 4 from November to January), so the facade gets almost no direct sun.

## Method notes

- Diffuse includes reflected sun (C_dc S - C_dcd S_d). On the facade that adds about 60 kWh/m2a against a sky-only diffuse (floor 1: 197 against 138), so leaving it out would understate floor 1 by about 15 %.
- 32 of 30 million diffuse values came out slightly negative (subtraction noise) and were set to 0; 66 Wh/m2 in total, negligible (`radiance/radiance.json`).
- The traced sun and DDS sun coefficients were compared on this scene at one day in seven: the wirings' energy differed by 0.4 to 0.7 % and their gains over central by 0.3 points or less (ADR-007).
- One sun position per hour (mid-hour). Shadow edges move about 15 degrees of sun azimuth per hour; that is the largest approximation in the direct term.
