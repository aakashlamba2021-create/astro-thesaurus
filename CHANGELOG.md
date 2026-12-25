# Changelog

## Redesign (branch `ui-redesign`, not merged)

### Added
- The simulation fills the window and is seen in space, with perspective, or exactly from above. Drag, scroll and pinch
  turn and zoom it. Planets, moons and stars are drawn as lit globes in the browser, without picture files.
- Timeline: look back at any computed moment, or drag ahead to load another date of the solar system.
- One bar for systems and questions.
- A portrait and the facts of the selected body, orbit lines, a distance ruler and a calendar.
- Analyse: one body or all bodies in one chart, with a small chart of each.
- Build: one body at a time, with sliders and a live preview of the starting positions.
- Ask: numbers of an answer shown large, with a drawing of the orbit or transfer.

### Changed
- Four screens (Explore, Analyse, Build, Ask) replace the panels on the left, on the right and under the view.
- Drawing settings are in the View menu. The trail length slider now runs from short to long.
- The orbital plot shows distance and speed on separate axes. Its numbers are unchanged.
- E opens or closes Analyse, which holds the energy error. New custom systems get calmer default colours.

### After the usability audit
- The search bar and its button keep their place and size while typing and while a simulation runs. Suggestions are a
  list attached to the bar, for mouse, touch and keyboard.
- Three kinds of button (primary, secondary, ghost) with one shape and one text size.
- The view tools stand directly above the timeline, on phones too. The examples are in a grid, and those of the
  assistant stand at its question field.
- "Create custom system" is the main action of the start screen. Repeated instructions are gone.
- Clearer keyboard focus, a main landmark, and a tab order that follows the screen.

Physics, datasets, the API, server messages and the other keyboard shortcuts are unchanged.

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
