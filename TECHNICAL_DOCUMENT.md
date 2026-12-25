# Astro Thesaurus v2.2 — Technical Document

**Document Version:** 2.2  
**Date:** December 24, 2026  
**Project:** AI-Powered Orbital Dynamics Simulator with RAG-Enhanced Chatbot

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [Architecture](#2-architecture)
3. [Component Reference](#3-component-reference)
4. [Data Layer](#4-data-layer)
5. [Physics Engine](#5-physics-engine)
6. [AI & RAG Pipeline](#6-ai--rag-pipeline)
7. [Simulation Engine (REBOUND)](#7-simulation-engine-rebound)
8. [WebSocket Protocol](#8-websocket-protocol)
9. [Frontend](#9-frontend)
10. [API Reference](#10-api-reference)
11. [Deployment](#11-deployment)
12. [Dataset Inventory](#12-dataset-inventory)
13. [Validation & Benchmarks](#13-validation--benchmarks)

---

## 1. System Overview

Astro Thesaurus v2.2 is a real-time orbital mechanics platform combining:

- **N-body physics simulation** using the REBOUND integrator, streamed at 30 FPS over WebSocket
- **RAG (Retrieval-Augmented Generation) chatbot** backed by ChromaDB and a local model via Ollama (Llama 3.1 by default), with numbered sources
- **Keplerian trajectory engine** for analytical orbit computation and Hohmann transfer calculations
- **Scenario generator** that prefers formulas, NASA data and catalogues, and uses the language model only for free-form requests

The system runs locally and needs no API keys. All AI inference runs through the user's Ollama instance. The only outside services are NASA JPL Horizons (live positions), Google Fonts and, when the 3D view is opened, cdnjs (Three.js).

---

## 2. Architecture

```
                    BROWSER  index_rebound.html
                       │ HTTP + WebSocket :8000
                       ▼
        websocket_server.py   /  /ws/sim  /api/*      (blocking work runs in threads)
             │                                   │
             ▼                                   ▼
   simulation_service.py                  chat_service.py  ◄── api_server.py :8001 (legacy)
     │        │        │                    │      │       │
     │        │        │                    │      │       └─ physics_engine, visualizer
     │        │        │                    │      │          (two-body orbits, Hohmann, plots)
     │        │        │                    │      └─ intent_parser ─► ollama_client ─► Ollama
     │        │        │                    └─ query_rag ─► catalog (datasets/)
     │        │        │                                 ─► chroma_db/  or  knowledge_base
     │        │        └─ approx_ephemeris (Horizons unreachable)
     │        └─ rebound_engine ─► REBOUND, NASA JPL Horizons
     │              └─ orbital_accuracy
     └─ ai_scenario_generator
            1. formulas and built-in systems
            2. Horizons (real planets)
            3. catalog (exoplanet systems)
            4. ollama_client ─► resolve_orbits ─► scenario_validator

   config.py: settings for all modules
```

### Port Layout

| Port | Service | Protocol |
|------|---------|----------|
| 3000 | `server_v2.js` – optional static file server | HTTP |
| 8000 | `websocket_server.py` – simulation & chat API (primary; serves `index_rebound.html`) | HTTP + WebSocket |
| 8001 | `api_server.py` – chat-only API (legacy; used only by the retired `archive/index_v2.html`) | HTTP |
| 11434 | Ollama – local LLM inference | HTTP |

The three project servers listen on 127.0.0.1 unless `ASTRO_HOST` says otherwise.

---

## 3. Component Reference

### `websocket_server.py`
Primary backend server (FastAPI): page, `/ws/sim` stream and REST API (sections 8 and 10). One
`SimulationSession` per connection. Language model, database, Horizons and integration calls run in worker
threads, so a slow request does not delay other clients. A failed action produces an `error` message and
leaves the connection usable.

Scenarios are prepared in a pool of 8 threads of their own, so waiting for the language model or NASA cannot
stop running simulations. A connection occupies at most two of them, and of further starts only the newest is
kept. At most 16 slow REST calls run at once.

At most 32 messages per connection wait for an answer; then the server stops reading until there is room.
Messages above 200,000 characters are refused.

### `errors.py`
`describe(exception, fallback)` turns an exception into a sentence for the user. Texts written for users are
passed on, Python's own messages are replaced by the fallback and logged on the server.

### `time_scales.py`
Dates are entered in UTC, while Horizons reads Julian dates as TDB. The difference is 69.184 s since 2017.
`utc_to_tdb()` and `tdb_to_utc()` use the leap-second table from 1972 and a polynomial for ΔT (Espenak and
Meeus) before that, when dates are read as Universal Time. The engine keeps its epoch in TDB.

### `simulation_service.py`
`prepare(prompt, custom_bodies, date)` turns a request into a loaded engine and a `data_source` label. If Horizons
cannot be reached, planets come from `approx_ephemeris.py` and are labelled `approximate`. Downloaded
positions are reused for one hour; the reported epoch is always the one used. `date` is an ISO date or time in
UTC, 1600 to 2500. The approximate positions cover 1800 to 2050 only; other dates give an error without Horizons.

### `chat_service.py`
`answer(message)` for both servers. See section 6.

### `rebound_engine.py`
Wraps the REBOUND C library through its Python bindings. Provides:
- `load_scenario(dict)`, `load_from_horizons(names, integrator, epoch_jd)`
- `step(n)` — advances by `n × t_per_frame` and returns a frame dict
- `reset()` — restores an exact copy of the initial state (no network needed)
- `snapshot()` — independent copy for reading in another thread
- Time step: 1/100 of the fastest passage at closest approach, at most 0.001 yr. It matters for the fixed-step
  integrators (`whfast`, `leapfrog`). A `dt` given in a scenario is kept, with a warning if it is longer than that
- `get_sample()` — elements and angular momentum error for charts and export
- After a burn, the drift references shift by the change the burn makes, so a burn is not counted as an error
- `energy_drift()`, `angular_momentum_drift()` — relative errors, or `None` where the measure has no meaning
- Merging collisions, impulsive burns, and a 5-second limit per step (`SimulationStalled`)
- Builders: solar system, figure-8, binary, Lagrange points L1–L5, resonance, Hohmann transfer

### `ai_scenario_generator.py`
`get_scenario(request)` tries built-in scenarios, then Horizons, then the exoplanet catalogue, then the
language model. Returns `source` (`builtin`, `catalog` or `ai`) and `notices`. The model describes each orbit
by host, semi-major axis and eccentricity; `resolve_orbits()` computes positions and velocities. A rejected
reply is sent back once with the reason.

### `scenario_validator.py`
- `normalize_scenario()` — checks types, ranges, duplicate names and coincident bodies. Raises `ScenarioError`
- `validate_scenario(scenario, auto_fix, request)` — finds the body each object really orbits (moons, planets of
  binaries), classifies the orbit and lists questionable ones
- With `auto_fix` (AI scenarios only) it replaces the velocity of a body that is almost at rest or faster than
  10× escape speed, unless the request asks for such motion. `modifications` and `original_scenario` record it.
  Elliptical, highly eccentric and hyperbolic orbits are never made circular

### `orbital_accuracy.py`
Separate metrics for integration error, stability, reference elements and position against Horizons. See
[`VALIDATION.md`](VALIDATION.md).

### `query_rag.py`, `catalog.py`, `knowledge_base.py`
- `is_orbital_query(text)` — whole-word domain check
- `retrieve(question)` — dataset rows for named objects, planet notes, then vector search. Matches with a
  distance above 1.32 are dropped. Keyword search over the notes when there is no database
- `query_rag`, `query_rag_by_type`, `query_rag_multi` — older string interface, kept
- `status()` — readiness for health checks

### `intent_parser.py`
`parse_intent(text)` recognises common requests by rules and asks the model only for unclear ones. Result:

```json
{
  "intent": "simulate|query|explain|plot|compare|unknown",
  "body": "mars",
  "action": "orbit|transfer|lagrange|resonance|flyby|explain|list",
  "duration_days": 730,
  "reference": "sun",
  "plot_type": "orbit|histogram|phase|hr|trajectory",
  "is_orbital": true
}
```

### `ollama_client.py`
The only code that calls Ollama. Raises `OllamaError` with `kind` `unavailable`, `model_missing`, `timeout` or
`bad_response`.

### `physics_engine.py`
Analytical Keplerian engine (no N-body):
- Solves Kepler's equation using Newton–Raphson iteration
- Computes elliptic trajectories at 500 sample points
- Implements the Hohmann transfer $\Delta v$ equations
- Speeds in AU/day and km/s; Δv in AU/yr and km/s

### `orbital_physics.py`
Pure-math helper library (no external dependencies). Exported functions:

| Function | Description |
|----------|-------------|
| `circular_orbit_velocity(M, r)` | $v = \sqrt{GM/r}$ in AU/yr |
| `orbital_period(M, r)` | $T = 2\pi\sqrt{r^3/GM}$ in years |
| `velocity_from_period(r, T)` | $v = 2\pi r / T$ |
| `binary_velocities(m1, m2, sep, e)` | Velocities for a binary pair |
| `escape_velocity(M, r)` | $v_{esc} = \sqrt{2GM/r}$ |

### `visualizer.py`
Matplotlib-based static plot generator. All figures are rendered to PNG and returned as base64 strings. Supports:
- Orbital path with velocity colour-mapping
- Distance and speed vs time line charts
- Hohmann transfer diagrams

### `rebuild_balanced.py`
Database builder. Fills a staging collection and swaps it in only when complete, so a failed build keeps the old database.

### `server_v2.js`
Optional Node.js server for the two pages on port 3000. Serves only a fixed list of files, never the project folder.

### `local_access.py`
Refuses HTTP and WebSocket requests whose `Host` is not this server's (protection against DNS rebinding).
`localhost`, `127.0.0.1` and `[::1]` work on any port; other names need `ASTRO_ALLOWED_HOSTS`.

### `grounding.py`
Compares each number and unit in a written answer with the retrieved data. Correct conversions count.

### `api_server.py`
Legacy chat-only FastAPI server (port 8001), predating `websocket_server.py`.
Serves `/api/chat` for `archive/index_v2.html` only, through the same `chat_service.py` — no simulation streaming. New
work should go through `websocket_server.py`; this file is kept solely for
that retired page.

---

## 4. Data Layer

### ChromaDB Vector Store

**Location:** `./chroma_db/`  
**Collection:** `orbital_dynamics`  
**Total documents:** 1,236  
**Embedding model:** ChromaDB default (all-MiniLM-L6-v2)

| Type | Count | Source |
|------|-------|--------|
| Curated notes (27 concepts, 1 comet) | 28 | Hand-written (`knowledge_base.py`) |
| Solar system planets | 8 | Hand-written |
| Exoplanets | 500 | NASA Exoplanet Archive (`datasets/exoplanets.csv`) |
| Asteroids | 100 | JPL Small-Body Database (`datasets/asteroids.json`) |
| Jupiter Trojans | 100 | JPL Small-Body Database (`datasets/trojan.json`) |
| Comets | 500 | JPL Small-Body Database (`datasets/comet.json`) |

Metadata schema per document:

```jsonc
{
  "source": "name of the dataset file or curated notes",
  "type": "planet | concept | exoplanet | asteroid | trojan | comet",
  "title": "string"
}
```

### Curated Concept Topics

Kepler's three laws, Vis-Viva equation, Hohmann transfer, Lagrange points (L1–L5), Roche limit, orbital resonance, three-body problem, eccentricity, escape velocity, gravity assist, tidal locking, orbital perturbation, binary star systems, orbital inclination, semi-major axis, Halley's Comet, Hill sphere, barycentre, precession, Kozai–Lidov mechanism, synodic period, geostationary orbit, N-body integrators and others; the full list is `CONCEPTS` in `knowledge_base.py`.

---

## 5. Physics Engine

### Keplerian Orbit Computation (`physics_engine.py`)

Propagation follows standard two-body orbital mechanics using the eccentric anomaly. For a body with semi-major axis $a$ and eccentricity $e$:

$$M(t) = \frac{2\pi t}{T}$$

Kepler's equation is solved with Newton–Raphson:

$$E_{n+1} = E_n + \frac{M - E_n + e\sin(E_n)}{1 - e\cos(E_n)}$$

True anomaly:

$$\nu = 2\arctan\!\left(\sqrt{\frac{1+e}{1-e}}\tan\frac{E}{2}\right)$$

Radius:

$$r = \frac{a(1-e^2)}{1+e\cos\nu}$$

Speed (Vis-Viva, converted to AU/day):

$$v = \frac{1}{365.25}\sqrt{GM\!\left(\frac{2}{r}-\frac{1}{a}\right)}$$

### Hohmann Transfer

For transfer from orbit $r_1$ to orbit $r_2$:

$$\Delta v_1 = \sqrt{\frac{GM}{r_1}}\!\left(\sqrt{\frac{2r_2}{r_1+r_2}}-1\right)$$

$$\Delta v_2 = \sqrt{\frac{GM}{r_2}}\!\left(1-\sqrt{\frac{2r_1}{r_1+r_2}}\right)$$

$$t_{transfer} = \pi\sqrt{\frac{(r_1+r_2)^3}{8GM}}$$

### Unit System

All physics uses solar units: AU (length), years (time), solar masses (mass).  
Gravitational constant: $G = 4\pi^2 \approx 39.48 \ \text{AU}^3\,\text{yr}^{-2}\,M_\odot^{-1}$

REBOUND uses the Julian year and a value 4 × 10⁻⁵ different. Scenario builders use REBOUND's own value
(`orbital_physics.G_REBOUND`), so that an orbit specified as circular is circular in the simulation.

The Hohmann results cover the heliocentric leg between circular, coplanar orbits. They leave out escape from
and capture by the planets.

---

## 6. AI & RAG Pipeline

### Query Flow

```
User message
    ▼
is_orbital_query()   ──(false)──► fixed reply, no model call
    ▼
retrieve()           dataset rows, planet notes, vector or keyword search
    ▼
parse_intent()       rules first, model only when unclear
    ▼
physics_engine       orbit or transfer, if asked for ──► entry marked CALCULATED, plot
    ▼
nothing found? ──► says so, no model call
    ▼
answer_with_rag()    numbered entries only ──► text with [n] citations
    ▼
checks               citations of missing entries removed; numbers compared with their units
                     (grounding.py); an answer without citations is marked
```

Without Ollama the retrieved and calculated entries are returned as they are. `answer_type` tells the four
cases apart: `ai`, `database`, `calculated`, `none`.

### LLM Configuration

| Parameter | Value |
|-----------|-------|
| Model | `llama3.1` (`ASTRO_MODEL`) |
| Endpoint | `http://127.0.0.1:11434/api/generate` (`ASTRO_OLLAMA_URL`) |
| Temperature | 0.1 |
| Max tokens | 200 intent, 400 answer, 4000 scenario |
| JSON mode | intent and scenario |
| Timeout | 120 s (`ASTRO_OLLAMA_TIMEOUT`) |

The v2.1 changes were tested with `qwen2.5-coder:7b`. Answers from Llama 3.1 were not tested.

### Scenario Generation Prompt

The model returns a JSON object in the scenario schema below, with an `orbit` object in place of coordinates:

```json
{"name": "Planet b", "mass": 0.000003, "orbit": {"around": "Star", "a": 1.0, "e": 0.03, "inclination_deg": 0}}
```

`around` may be a list of names, to orbit their barycentre. The body starts at periapsis with

$$v = \sqrt{\frac{GM}{a}\cdot\frac{1+e}{1-e}}$$

Flybys, collisions and free fall use explicit `x, y, vx, vy`.

---

## 7. Simulation Engine (REBOUND)

### Integrators

| Key | REBOUND integrator | Best for |
|-----|--------------------|----------|
| `ias15` | IAS15 (15th-order Gauss-Radau, adaptive) | Default; chaotic systems, close encounters |
| `whfast` | WHFast (symplectic) | Long-term planetary systems |
| `mercurius` | MERCURIUS (hybrid) | Mixed: distant WHFast + nearby IAS15 |
| `leapfrog` | Leapfrog | Fast, lower accuracy |
| `bs` | Bulirsch–Stoer | High-accuracy short integrations |

### Scenario Schema

```jsonc
{
  "name": "string",
  "description": "string",
  "units": "solar",            // AU / yr / Msun, or "normalized" (G = 1)
  "integrator": "ias15",
  "t_per_frame": 0.005,        // simulation years advanced per frame
  "scale": 180,                // AU → canvas pixels hint
  "bodies": [
    {
      "name": "string",
      "mass": 1.0,             // solar masses
      "x": 0.0,                // AU
      "y": 0.0,                // AU
      "vx": 0.0,               // AU/yr
      "vy": 6.28,              // AU/yr   (z and vz are optional)
      "physical_radius": 0.0047,  // AU, optional; used for collisions
      "gravity": true,         // false: feels gravity but exerts none
      "color": "#fff200",
      "radius": 15,            // canvas pixels
      "type": "star|planet|moon|comet|asteroid|blackhole|neutron|debris|spacecraft"
    }
  ]
}
```

### Frame Format (Server → Client)

```jsonc
{
  "type": "frame",
  "data": {
    "t": 1.23,                        // simulation time (years)
    "N": 4,                           // number of bodies
    "energy_drift": 3.2e-10,          // |E - E₀| / |E₀|, or null if not meaningful
    "collision": false,               // bodies merged since the last frame
    "events": [],                     // optional, e.g. burns, each with a "message"
    "sample": {                       // optional, about 10 times a second, for charts and export
      "momentum_drift": 1.1e-15, "elements": [] },
    "bodies": [
      { "name": "Sun",  "x": 0.0, "y": 0.0, "z": 0.0, "vx": 0.0, "vy": 0.0, "vz": 0.0, "speed": 0.0,
        "mass": 1.0, "color": "#fff200", "radius": 15, "type": "star" }
    ]
  }
}
```

Energy drift is an integration quality indicator. It says nothing about agreement with the real system.

---

## 8. WebSocket Protocol

**Endpoint:** `ws://localhost:8000/ws/sim`  
**Encoding:** UTF-8 JSON text frames

### Client → Server Messages

| Action | Required fields | Description |
|--------|-----------------|-------------|
| `start` | `prompt`; optional `fps` (1–60), `steps_per_frame` (1–100), `custom_bodies`, `date` (UTC, e.g. `1969-07-20T20:17`), `paused` | Begin or replace the simulation |
| `pause` | — | Halt frame streaming |
| `resume` | — | Continue streaming |
| `reset` | — | Return to t = 0, paused; speed is kept |
| `stop` | — | Stop, or cancel a scenario that is still being prepared |
| `set_speed` | `multiplier` (0.01–100) | Scale simulated time per frame; applies to later scenarios too |
| `get_elements` | — | Request orbital elements |
| `get_accuracy` | — | Request the accuracy report; streaming continues meanwhile |

Example:
```json
{ "action": "start", "prompt": "hot Jupiter system", "fps": 30 }
```

A custom body has `name`, `mass` and either a position and velocity or an `orbit`. Angles are in degrees and
refer to the ecliptic; all but `around` and `a` are optional:
```json
{ "name": "Tilted giant", "mass": 0.00095, "orbit": { "around": "Star", "a": 3, "e": 0.2,
  "inclination_deg": 35, "node_deg": 60, "periapsis_deg": 90, "anomaly_deg": 0 } }
```

### Server → Client Message Types

| `type` | Description | Key fields |
|--------|-------------|------------|
| `scenario` | Sent once after scenario loads | `name`, `description`, `N`, `integrator`, `scale`, `bodies_meta[]`, `units`, `data_source`, `notices[]`, `orbits[]`, `modifications[]` |
| `frame` | Sent at the frame rate | `t`, `N`, `bodies[]`, `energy_drift`, `collision`, `events[]` |
| `elements` | Orbital elements per body, with the `primary` it orbits | list |
| `accuracy` | Accuracy report | `metrics`, `limitations`, … |
| `status` | Human-readable progress message; "Nothing is running" answers an action that needs a simulation | `message` |
| `error` | Error notification; the connection stays open | `message` |

`data_source` is `{kind, label, epoch}` with kind `horizons`, `approximate`, `builtin`, `catalog`, `ai` or `editor`.
Connections from web pages of other sites are refused (see `ASTRO_CORS_ORIGINS`), and so are requests for
foreign host names (`ASTRO_ALLOWED_HOSTS`).

---

## 9. Frontend

### Files

| File | Purpose |
|------|---------|
| `index_rebound.html` | Primary UI — simulation canvas + chat (default served at `/`) |
| `index_v2.html` | Leads to the primary UI |
| `archive/index_v2.html` | The retired chat-focused page. Its animations run a simplified gravity loop in the browser with arbitrary units, not REBOUND |

### History, charts and export

The page keeps the frames that carry a `sample` (at most 3,000 times; when full, every second one is dropped).
Functions that prepare data are separate from those that draw:

| Data | Drawing and controls |
|---|---|
| `recordHistory`, `chartBodies`, `elementSeries`, `errorSeries` | `drawCharts`, `drawChart`, `chartLegend` |
| `historyToCsv`, `historyToJson` | `exportHistory` |
| `shiftDate`, `chosenDate` | `showDate`, `initDateBar` |
| `customBodies`, `previewSystem` | `renderEditor`, `drawBuild`, `startCustom` |
| `monthDays` | `showMonth` |
| `mainBody`, `bodyFacts` | `updateBodies` |
| `describeAnalysis`, `elementSeries` | `drawSmallCharts` |
| `timeTicks`, `nearestSample`, `showMoment` | `showTime`, `initTimeline` |
| `isQuestion` | `runCommand` |
| `answerHeadline`, `parseNote`, `figureOf` | `showFigure`, `drawFigure` |

### Design System

Space fills the window and the controls lie on it. Colour belongs to the bodies, the data and warnings.

| Token | Value | Usage |
|-------|-------|-------|
| `--bg` | `#04060a` | Page background |
| `--ink` / `--soft` | `#f6f4ef` / `#b9bcc4` | Text and the main action / secondary text |
| `--glass` / `--menu` | dark, 72% / 96% opaque | Groups of options on the view / menus |
| `--button` | grey, 82% opaque | Secondary buttons |
| `--line` | white at 14% | Dividers and outlines |
| `--accent` | `#f0b27a` | Colour of the selected body, set by the page |
| `--gold` / `--red` / `--green` | `#f0c070` / `#ff9382` / `#7fc8a0` | Warning / error / good state |

Every button has one of three classes and shares its shape and text; `.btn` adds the usual size, `.icon-only` hides the
text from view but not from screen readers:

| Class | Used for |
|---|---|
| `primary` | The main action of a group. A chosen option of a group looks the same |
| `secondary` | Other actions |
| `ghost` | Options, switches, navigation, rows of data |

`#sim-go` has a fixed width and `.sim-bar` is outside the flow, so nothing can move the search bar. Its suggestions
follow the ARIA combobox pattern: the rows are made once, and the focus stays in the field (`suggestionKey`).

The typeface is Geologica, with Segoe UI or the system font without internet. Icons are CSS masks (`--i-*`, class
`icon`), so the text of a button stays plain text. Movements are off when the system asks for reduced motion.

`NATURAL_COLORS` and `bodyColor()` choose the colours of the drawing. The colours in scenarios and exports are unchanged.

### Layout

One canvas fills the window. `currentView`, also on `body[data-view]`, says what lies on it:

| View | Screen | Content |
|---|---|---|
| `sim` | Explore | System, portrait and facts of the selected body, row of bodies, timeline |
| `charts`, `plot` | Analyse | Charts, table, accuracy report, orbit plot |
| `build` | Build | Editor of a custom system with its preview |
| `ask` | Ask | Assistant, with a figure for the answer |

`stagePlace()` gives the place and size of the system for each view, and `moveStage()` moves it there. The navigation is
a rail on the left, and a bar at the bottom up to 760 px, where controls are at least 44 px high.

### Canvas Renderer

- HTML5 `<canvas>` with 2D context, redrawn from the latest frame. Nothing in the drawing feeds back into the physics
- **Camera** (`toPixel`, `look`): turns the simulated x, y, z by yaw and pitch, with slight perspective. *From above* is
  the exact plan view from ecliptic north, where prograde motion is anticlockwise. The scale fits the largest distance
- **Orbit lines** (`orbitLines`, `orbitEllipse`): the osculating ellipse from the current state vectors, around the
  common centre of mass of the body and the main mass. Drawn only if the heaviest body has at least 50 times the mass
  of all others together, the eccentricity is at most 0.98, the body is farther than 3 Hill radii from any heavier
  neighbour, and there are at most 24 bodies
- **Trails** (`drawTrails`): the newest positions (at most 360), fading towards the old end
- **Distance scale**: logarithmic in radius when orbit sizes differ by more than 8×, otherwise true; the view
  shows which, a ruler shows distances from the centre, and the Scale button overrides the choice
- **Body sizes** are symbols, not to scale. Globes (`globes`: `SURFACES`, `texture`, `globe`) are drawn from noise and
  a few known features; they are illustrations, not maps. Earth's coastlines are Natural Earth data (public domain).
  Stars and haze are decoration
- **Velocity coloring** (C key): trails coloured by speed, blue (slow) to red (fast)
- **Earlier moments** (`moment`, `showMoment`): the samples kept for charts, shown as computed. The simulation is paused
  meanwhile and is not changed
- **3D view**: Three.js, loaded on first use with an integrity check; shows the simulated x, y, z with the same
  colours, orbit lines, trails and names

---

## 10. API Reference

### `POST /api/chat`

Request:
```json
{ "message": "What is a Hohmann transfer?" }
```

Response:
```jsonc
{
  "text": "A Hohmann transfer is... [1]",
  "plot": "<base64 PNG | null>",
  "data": { "semi_major_axis_au": 1.524, ... },
  "intent": { "intent": "explain", "body": null, "action": "transfer", ... },
  "sim_prompt": "string | null",          // set when the question asks for a simulation
  "answer_type": "ai | database | calculated | none",
  "model": "llama3.1 | null",
  "sources": [ { "n": 1, "title": "...", "source": "...", "kind": "calculated | retrieved", "cited": true } ],
  "notes": [ "assumptions and problems" ]
}
```

### `POST /api/simulate`

Request:
```json
{ "prompt": "simulate a hot Jupiter system", "frames_per_second": 30, "steps_per_frame": 2 }
```

`prompt` up to 2000 characters, `frames_per_second` 1–120, `steps_per_frame` 1–100; other values give 422.

Response: `scenario`, `source`, `frames[]` (5 seconds, at most 300), `elements[]`, `data_source`, `notices[]`.
400 with `error` if the scenario cannot be created.

### `GET /api/health`

Always 200 while the server runs:
```json
{ "status": "online", "rebound": "5.1.1", "model": "llama3.1", "rag_docs": 1236,
  "rag_ready": true, "ollama": true, "model_installed": true, "messages": [] }
```

### `GET /api/accuracy?years=0`

Loads the solar system from Horizons, integrates 0–1000 years, returns the accuracy report.

### `GET /api/horizons`, `GET /api/examples`

Solar system as a scenario, now or for `?date=1969-07-20T20:17` (UTC); example prompts.

### Errors

Every error answer has `error` with a sentence for the user. Invalid input gives 422, with the fields in `detail`.

---

## 11. Deployment

### Prerequisites

Pinned exact versions live in [`requirements.txt`](requirements.txt) and
[`.python-version`](.python-version); `setup.sh`
(Linux, macOS) and `setup.ps1` (Windows) check the prerequisites before installing.

| Dependency | Version (pinned) | Install |
|------------|-------------------|---------|
| Python | 3.13; test suite also run on 3.11 | system |
| C compiler | any (gcc/clang) | `build-essential` (Debian/Ubuntu) / Xcode CLT (macOS) — only where `rebound` has no prebuilt package |
| Node.js | ≥ 18, optional | system |
| Ollama | latest, optional | `ollama.com/download` |
| REBOUND | 5.1.1 | `requirements.txt` |
| FastAPI | 0.141.1 | `requirements.txt` |
| Uvicorn | 0.52.3 (`[standard]` extra, for WebSocket support) | `requirements.txt` |
| ChromaDB | 1.5.9 | `requirements.txt` |
| Pydantic | 2.13.4 | `requirements.txt` |
| tokenizers | < 1.0 (ChromaDB 1.5.9 fails with 1.0) | `requirements.txt` |
| NumPy | 2.5.2 (2.4.3 on Python 3.11) | `requirements.txt` |
| Matplotlib | 3.11.1 | `requirements.txt` |
| Requests | 2.34.2 | `requirements.txt` |
| Astroquery | 0.4.11 | `requirements.txt` |

### Setup Sequence

```bash
# 1. venv, pinned Python packages, prerequisite checks (Windows: setup.ps1)
./setup.sh
source .venv/bin/activate

# 2. Pull LLM model (optional, requires Ollama running)
ollama pull llama3.1

# 3. Build vector database (one-time)
python rebuild_balanced.py

# 4. Start the server, then open http://localhost:8000
python websocket_server.py
```

CI (`.github/workflows/ci.yml`) is configured to install the pinned packages on Linux and Windows,
import every module, run the offline tests and build the database.

### Database Rebuild

Run `rebuild_balanced.py` to regenerate the ChromaDB collection:

```bash
python rebuild_balanced.py
```

The script processes sources in this order:
1. 36 hand-written notes (27 concepts, 8 planets, 1 comet)
2. 500 exoplanets from `datasets/exoplanets.csv`
3. 100 asteroids from `datasets/asteroids.json`
4. 100 Jupiter Trojans from `datasets/trojan.json`
5. Comets from `datasets/comet.json`

Total ingest time: ~30–90 seconds depending on hardware.

### Adding New Concepts

Add the note to `CONCEPTS` in `knowledge_base.py`, then run `python add_concept.py`. It updates the existing
collection without a full rebuild. `python add_concept.py id "text"` adds a note until the next rebuild.

---

## 12. Dataset Inventory

| File | Format | Contents |
|------|--------|----------|
| `datasets/exoplanets.csv` | NASA CSV | 6,107 confirmed exoplanets (pl_name, pl_orbsmax, pl_orbeccen, pl_bmassj, hostname) |
| `datasets/exoplanet_mass_types.csv` | CSV | For each listed mass: measured, minimum (M sin i), upper limit, estimated from the radius, or unknown because the archive has since changed the value. Made by `datasets/download_mass_types.py` |
| `datasets/asteroids.json` | JSON object | 1,000 asteroids from the JPL Small-Body Database, as `fields` and rows in `data` |
| `datasets/trojan.json` | JSON object | 1,000 Jupiter Trojans, same source and layout |
| `datasets/comet.json` | JSON object | 500 comets, same source and layout |
| `datasets/planets_horizons.json` | JSON | 8 planet state vectors from JPL Horizons |
| `datasets/mars_elements.json` | JSON | High-precision Mars orbital elements |
| `datasets/small_body.json` | JSON object | 5,000 small bodies, same source and layout |
| `datasets/nearby_stars.csv` | CSV | Nearby star catalog (SIMBAD) |
| `astro-data.json` | JSON | Aggregated reference data |

---

## 13. Validation & Benchmarks

Full methodology, reproduction commands, and results live in
[`VALIDATION.md`](VALIDATION.md). Summary:

- **`tests/`** — pytest suite covering closed-form physics (Kepler, vis-viva,
  Hohmann Δv vs textbook values), REBOUND energy/momentum conservation, and
  the `orbital_accuracy.py` metrics, scenarios, chat, servers and pages, including a regression check that
  a poorly-suited integrator scores measurably worse than `ias15` on the same
  orbit. Offline tests run in CI on every push (`pytest -m "not network"`); Horizons-dependent ground-truth tests run best-effort
  (`pytest -m network`).
- **`benchmarks/integrator_comparison.py`** — deterministic, offline
  benchmark integrating a 9-body Sun+planets system under `ias15`, `whfast`,
  and `leapfrog` for 50 years, producing the energy-drift comparison figure
  referenced in the README's accuracy claim.

---

## Appendix A — Orbital Mechanics Reference

| Symbol | Meaning | Unit |
|--------|---------|------|
| $a$ | Semi-major axis | AU |
| $e$ | Eccentricity | — |
| $T$ | Orbital period | yr / days |
| $M$ | Mean anomaly | rad |
| $E$ | Eccentric anomaly | rad |
| $\nu$ | True anomaly | rad |
| $r$ | Orbital radius | AU |
| $v$ | Orbital speed | AU/yr or km/s |
| $\Delta v$ | Delta-v | km/s or AU/yr |
| $G$ | Gravitational constant | $4\pi^2$ (solar units) |

**Common velocity conversions:**  
1 AU/yr ≈ 4.740 km/s

---

## Appendix B — Body Type Color Guide

| Type | Color | Hex |
|------|-------|-----|
| Yellow star | Yellow | `#fff200` |
| Blue star | Light blue | `#aaddff` |
| Red dwarf | Red | `#ff4444` |
| Earth-like planet | Cyan-green | `#4fffb0` |
| Mars-like planet | Orange | `#ff6b35` |
| Gas giant | Tan | `#c88b3a` |
| Black hole | Dark purple | `#220022` |
| Moon / rocky | Grey | `#cccccc` |
| Comet | Ice blue | `#aaddff` |

---

*End of Technical Document*
