# Changelog

## Redesign (branch `ui-redesign`, not merged)

### Added
- Bodies panel with distances and the facts of the selected body, orbit lines, a distance ruler, a calendar, and a
  preview in the editor for custom systems.
- Charts over time, the accuracy report and the orbital elements in one panel under the simulation.
- On phones, one section at a time with larger buttons.

### Changed
- New look: neutral dark colours, one typeface, drawn icons. Planets have natural colours in the drawing.
- Drawing settings moved into the Display menu. The trail length slider now runs from short to long.
- The orbital plot shows distance and speed on separate axes. Its numbers are unchanged.
- Without a language model, further stored notes open together with the sources.

Physics, datasets, server messages and keyboard shortcuts are unchanged. New custom systems get calmer default
colours, and E now shows or hides the results panel with the energy error.

## 2.2 (not released yet)

### Added
- Planet positions for any date from 1600 to 2500, with steps, notable dates and a paused start. A date can also
  be written in the request.
- Charts of orbital elements and numerical errors over time.
- Export as CSV and JSON.
- Exoplanet masses that are minimum values, upper limits or estimates from the radius are named as such, in the
  simulation notes and in chat. The values used are unchanged. Run `python rebuild_balanced.py` once so that a
  database built earlier has these notes too.
- Editor for custom systems, including inclination and the other orbit angles.
- `date` and `paused` for the `start` message, `sample` in frames, `?date=` for `/api/horizons`.

### Fixed
- **Time scale:** dates in UTC were passed to NASA JPL Horizons as TDB, so positions were 69 s early.
- **Short orbits:** the fixed-step integrators used one step for all systems, too coarse for orbits of a few days.
  The step now follows the fastest orbit.
- **Engine burns:** a burn counted as an error of angular momentum and, for massless craft, of energy.
- Error messages are sentences for users instead of Python texts. Details are logged on the server.
- Inputs from the page and the API are checked more strictly, for example text where a yes/no value belongs.
- A connection can queue at most 32 messages, and the size limit applies before a message is read.
- A failed download from Horizons is tried once more.

### Changed
- `index_v2.html` is retired. Its address leads to the current page; the file is in `archive/`.
- Reported dates are in UTC and may differ by about a minute from those of v2.1.
- Tests also run on GitHub for `release/` branches.

## 2.1 (2026-12-24)

Review and repair of version 2.0: see [AUDIT.md](AUDIT.md).

## 2.0

The original version by [amanagarwal-28](https://github.com/amanagarwal-28/astrotherasusv2.0), tag `v2.0`.
