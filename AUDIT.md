# Astro Thesaurus v2.1: audit and changes

Date: 2026-12-24. Compared with the original v2.0 snapshot, kept unmodified on the `main` branch.
All work is on `improve/v2.1-audit`. Architecture and interfaces: [TECHNICAL_DOCUMENT.md](TECHNICAL_DOCUMENT.md).
Test method and results: [VALIDATION.md](VALIDATION.md).

## 1. Kept as it was

Python, FastAPI, REBOUND, ChromaDB, Ollama, Canvas, WebSocket and Horizons; all datasets; both frontends and
their look; all REST paths, WebSocket actions and existing response fields; all original tests, unchanged.
New response fields were added next to the old ones. No runtime dependency was added, only version limits.

## 2. Problems found and fixed

"Reproduced" means the fault was triggered in the original code. "Read" means it was found by reading.

### Critical

| Problem and effect | Fix | Files | Covered by |
|---|---|---|---|
| **Any file could be downloaded** through the static server: `/../` left the project folder, `/.git/config` and source code were served, on all network interfaces (reproduced) | Fixed list of files; listens on 127.0.0.1 | `server_v2.js` | `test_static_server_exposes_nothing_else` |
| **Fresh installs could not build the database**: ChromaDB 1.5.9 pulls in tokenizers 1.0, which removed a function it uses (reproduced) | `tokenizers<1.0` | `requirements.txt` | Clean Windows install and build |
| **Hohmann transfer broke after one step**: spacecraft placed inside Earth, energy −∞, all bodies NaN (reproduced) | Massless spacecraft, correct phase angle, arrival burn, all eight planets | `rebound_engine.py` | `test_scenario_correctness.py` |
| **Eccentric binary flew apart**: e = 0.5 became e = 2.0, 322 AU apart after 50 years (reproduced) | Correct starting speeds | `rebound_engine.py` | same |
| **Figure-8 was not a figure-8**: wrong velocities and units (reproduced) | Published starting values, unit conversion | `rebound_engine.py` | same |
| **Reset crashed** every simulation loaded from NASA data and closed the connection (reproduced) | Restores a stored copy of t = 0 | `rebound_engine.py` | same, and a network test |
| **NASA positions had the wrong time**: recorded as midnight, loaded for another moment. After 0.1 years Mercury was off by 3.8 million km, grade F (reproduced) | One explicit date for loading and comparing. Now 531 km after 3 years | `rebound_engine.py`, `orbital_accuracy.py` | network test |

### High

| Problem and effect | Fix | Files | Covered by |
|---|---|---|---|
| Validator turned real orbits into circles (Halley at aphelion, interstellar flybys) and ignored moons' host planets (reproduced) | Classifies relative to the real host; explains instead of correcting; lists every change | `scenario_validator.py`, `orbital_physics.py` | `test_scenario_validator.py` |
| Speeds wrong by about 21,000×: Earth "371 AU/day" instead of 0.0172 (reproduced) | Correct conversion, km/s added | `physics_engine.py` | `test_physics_engine.py` |
| Requests led to other scenarios: Pluto–Charon → generic binary, Galilean moons → Sun and Jupiter, L1 → L4, Earth→Neptune → Mars→Earth (reproduced) | New routing; real moon and exoplanet systems from data | `ai_scenario_generator.py`, `catalog.py` | `test_scenario_correctness.py`, `test_ai_scenarios.py` |
| The model had to work out velocities, and in a trial with a 7B model all planets were unbound (reproduced) | It states host, a and e; the program computes velocities | `ai_scenario_generator.py` | `test_ai_scenarios.py`, trial with a real model |
| Slow requests blocked the whole server; invalid JSON or fps 0 ended the connection (read) | Worker threads, one session object per client, checked input | `websocket_server.py`, `simulation_service.py` | `test_servers.py` |
| One accuracy percentage mixed unrelated things, e.g. grade D for an orbit that is circular on purpose | Separate metrics with explanations | `orbital_accuracy.py` | `test_orbital_accuracy.py` |
| Chat gave no sources, sent weak matches to the model, and returned an error text as the answer without Ollama (read) | Numbered sources, distance limit, calculated values, citation and number checks, answers from the data without Ollama | `chat_service.py`, `query_rag.py` | `test_rag_and_chat.py` |
| Setup and CI imported modules that need the database before it exists (read) | Database opens on first use | `query_rag.py`, `setup.sh`, CI | `test_all_modules_import_without_a_database` |
| Any website could use the local API and stream (read) | Local pages only, unless configured | `config.py`, both servers | `test_cors_…`, `test_other_websites_…` |

### Medium

| Problem and effect | Fix |
|---|---|
| Curated notes contained wrong formulas and facts (James Webb at L1); 12 of 18 IDs in `add_concept.py` collided | One checked list in `knowledge_base.py`, unique IDs, update instead of add |
| No Horizons timeout or fallback | 20 s timeout, labelled approximate positions |
| Collisions never happened because radii were always 0 | Estimated radii where collisions are requested |
| 3D view showed an invented sine wave as height | Real z; flat systems look flat |
| View scale changed constantly, labels and glows smeared, trails ignored camera movement | Steady camera, separate trail layer, stated distance scale |
| Buttons stuck after errors or a lost connection; speed applied twice; Ctrl+R triggered Reset | Controls follow the real state |
| Server text inserted as HTML | Always inserted as text |
| Unusable on phones; few labels for screen readers | Stacked layout, focus outlines, labels, reduced motion |
| `numpy==2.5.2` cannot be installed on Python 3.11; benchmark crashed on Windows | Version per Python release; explicit encoding |

### Low

Wrong port in the `api_server.py` banner; perihelion and aphelion marked on partial orbits; hardcoded model and
version labels; documentation of endpoints that do not exist.

## 3. Behaviour that changed

- Servers listen on this computer only. Use `ASTRO_HOST=0.0.0.0` for network access. Pages opened directly as
  `file://` need `ASTRO_CORS_ORIGINS=null`; `http://localhost:8000` needs nothing.
- `/api/simulate` and `/api/accuracy` answer 422 for values outside the documented limits.
- `energy_drift` can be `null` where a relative error has no meaning.
- Prograde orbits now run anticlockwise on screen, the usual convention. Before, the view was mirrored.
- Plots without a stated duration show one full orbit instead of 365 days.
- Unusual orbits are no longer "corrected".

## 4. Your decision needed

1. **License.** The README says MIT, but there is no LICENSE file. Only the owner can add one.
2. **Unused code** in `index_rebound.html`: a preset list and the start of a custom-body editor. Left in place.
   Either finish it (section 5) or remove it.
3. **`index_v2.html`** animates with arbitrary units, next to a REBOUND frontend. It is now labelled
   illustrative. Keep, retire, or connect it to REBOUND?
4. **General relativity** through the REBOUNDx package would address the largest expected remaining error, for
   Mercury. It is a new dependency and a change of scientific assumptions, so it was not added.

## 5. Future features

Not implemented. Effort: S = small, M = medium, L = large.

| Feature | Effort | Scientific value | Fit with the current design |
|---|---|---|---|
| Presets menu | S | Low | List exists; needs only a menu |
| Export of data (CSV, JSON) | S | High | Frames and elements are already available |
| Follow-up questions in chat | S–M | Medium | Needs history in the request and prompt |
| Charts of a, e, energy over time | M | High | Elements are available; needs a time series message |
| Custom scenario editor | M | High | Server accepts and checks `custom_bodies`; needs a form with a, e, inclination |
| Inclined orbits | M | High | Engine, stream and 3D view already use z; built-in systems are still flat |
| Resonance angle display | M | High | Would show whether a resonance really holds |
| Spacecraft with several burns | M | Medium | Burn mechanism exists for the Hohmann arrival |
| Gravity assist | M–L | High | Physics works today; choosing the approach needs a search |
| Positions for a chosen date | S–M | High | `load_from_horizons` accepts a date; needs a control |
| Full patched-conic transfers | L | High | New calculation module with its own validation |

Suggested order: export, date selection, charts, then the editor with inclination.

## 6. Not verified

- Llama 3.1, the default model, was not installed here. Model paths were tested with `qwen2.5-coder:7b`.
- `setup.sh` was only syntax-checked, and the new CI workflow has not run. Tested on Windows 11 only.
- Video recording produces playable files with moving content in 2D and 3D. Smoothness was not judged: the test
  browser drew only about one frame per second in either view. Drawing one 3D frame took about 4 ms.
- Screen readers and physical phones were not tested; the phone layout was checked at 375 × 812.
