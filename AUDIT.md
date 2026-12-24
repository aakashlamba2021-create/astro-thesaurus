# Astro Thesaurus v2.1: audit and changes

This is the record of the v2.1 review. Several open points below are settled in v2.2; see [CHANGELOG.md](CHANGELOG.md).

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
| **Any file could be downloaded** through the static server: `/../` left the project folder, `/.git/config` and source code were served, on all network interfaces (reproduced) | Fixed list of files; listens on 127.0.0.1 | `server_v2.js` | `test_static_server_cannot_be_left`, `test_static_server_exposes_nothing_else` |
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
| Curated notes contained wrong formulas and facts (James Webb at L1, gravity assist, Roche limit); 12 of 18 IDs in `add_concept.py` collided | One checked list in `knowledge_base.py`, unique IDs, update instead of add |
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

### Found in the second review of v2.1

These faults were in v2.1 itself. Each fix has a test that fails without it.

| Problem and effect | Fix | Covered by |
|---|---|---|
| "Transfer from Earth to Pluto" ran Mars → Earth, "mars L4" showed Jupiter, extra bodies were dropped | One from/to rule for chat and simulator; anything unsupported is explained or goes to the model | `test_request_routing.py` |
| Many slow starts froze other clients (no frames for 12 s) | Separate threads, limit per connection | `test_many_slow_starts_…`, `test_health_answers_…` |
| A website could reach the local server through DNS rebinding | Host names are checked | `test_foreign_host_names_are_refused` |
| After Cancel, Pause and Accuracy got no reply and stayed stuck | The server answers, the page returns to its empty state | `test_actions_without_a_simulation_…`, `test_controls_…` |
| An accuracy report could describe the previous simulation | Reports belong to one start | `test_accuracy_of_a_replaced_…` |
| Copies of a simulation raised an error on contact instead of merging | Collision settings and burns are copied; the hidden warning is visible again | `test_snapshot_merges_…`, `test_trajectories_…` |
| Every search loaded its model from disk; every question waited for a stopped Ollama twice | Model kept in memory; "off" is remembered for 10 s | `test_the_embedding_model_is_loaded_once`, `test_ollama_being_off_…` |
| The number check accepted "687 kg" from "687 days" | Numbers are compared with units | `test_a_number_with_the_wrong_unit_is_caught` |
| Overlapping NASA downloads could redirect the program's output for good | One download at a time | `test_overlapping_horizons_downloads` |
| Facts of the v2.0 notes were missing | Restored after a check, see below | `test_facts_of_the_original_notes_…` |

The first v2.1 notes left out facts from `add_concept.py`. They are back, with the source of each:

| Fact | v2.0 | Now | Source |
|---|---|---|---|
| Inclination of Mars, Jupiter, Saturn | 1.850°, 1.304°, 2.485° | 1.85°, 1.304°, 2.486° | NASA NSSDC fact sheets |
| Phobos, Deimos: orbital period | 7.65 h, 30.3 h | same | same (0.31891 and 1.26244 days) |
| Earth: perihelion, aphelion | 0.983, 1.017 AU | same | same |
| Moon: orbital period | 27.32 days | same | same |
| Saturn: mean speed | 9.68 km/s | 9.67 km/s | same |
| Sun: escape velocity | 617.5 km/s | 617.6 km/s | same |
| Jupiter's moons | 95 | 115 (2026) | science.nasa.gov |
| Saturn's moons | not given | 293 (August 2026) | science.nasa.gov |
| Saturn's rings: extent | 282,000 km | same | science.nasa.gov |
| New Horizons passed Jupiter for a gravity assist | yes | same | science.nasa.gov |
| Jupiter Trojans | about 1 million | same, "larger than 1 km" added | Wikipedia, "Jupiter trojan"; an estimate |

The months of Earth's perihelion and aphelion and the near 5:2 ratio of Jupiter and Saturn were recalculated.
The date of the figure-8 paper and the short statements on tides and perturbations are general textbook
knowledge and were not looked up again.

## 3. Behaviour that changed

- Servers listen on this computer only. Use `ASTRO_HOST=0.0.0.0` for network access. Pages opened directly as
  `file://` need `ASTRO_CORS_ORIGINS=null`; `http://localhost:8000` needs nothing.
- `/api/simulate` and `/api/accuracy` answer 422 for values outside the documented limits.
- `energy_drift` can be `null` where a relative error has no meaning.
- Prograde orbits now run anticlockwise on screen, the usual convention. Before, the view was mirrored.
- Plots without a stated duration show one full orbit instead of 365 days.
- Unusual orbits are no longer "corrected".
- Requests the built-in scenarios do not cover are explained or sent to the language model. Before, a similar
  scenario ran. Without Ollama, "TRAPPIST-1 with a black hole" therefore gives a message.
- A server opened to the network answers to its IP address; other names need `ASTRO_ALLOWED_HOSTS`.
- Cancel and a failed start clear the page. `resume`, `reset`, `get_elements` and `get_accuracy` answer
  "Nothing is running" when that is the case.
- Chat answers without citations carry a note, and small numbers with a unit are checked too.
- `python query_rag.py` exits with 1 when the database cannot be used.
- NASA Live starts a simulation on the server. The page no longer calls `/api/horizons`, which still works.
- The distance scale becomes logarithmic when the outermost body is more than 8 times as far out as the
  innermost. Before, it depended on a span of 2 AU.

Scientific assumptions that differ from v2.0:

- **Hohmann transfer:** the planets' gravity is switched off, as the textbook formula assumes. The spacecraft
  has no mass. Escape and capture are not included.
- **Gravitational constant:** scenarios use REBOUND's value, 4 × 10⁻⁵ away from 4π². `physics_engine.py`,
  which calculates the chat's answers, still uses 4π².
- **Lagrange points:** the test body has no mass; before, it had 10⁻¹² solar masses.
- **Custom bodies** without a `physical_radius` get an estimated size, so they can merge on contact.
- **Orbital elements** refer to the body that is really orbited, which `primary` names, not always the first one.
- **`energy_drift`** is measured against the kinetic energy for orbits close to escape, where the total energy
  is nearly zero, and per orbiting body when all of them are massless. `overall` can be `null`.
- **Exoplanet masses** come from the archive's "best mass" column. For many planets that is a minimum mass
  (M sin i). The program does not say so.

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

- The database has to be updated once for the restored facts to be found by meaning: `python add_concept.py`.
  Planet notes are read directly and need nothing.
- Llama 3.1, the default model, was not installed here. Model paths were tested with `qwen2.5-coder:7b`.
- `setup.sh` was only syntax-checked, and the new CI workflow has not run. Tested on Windows 11 only.
- Video recording produces playable files with moving content in 2D and 3D. Smoothness was not judged: the test
  browser drew only about one frame per second in either view. Drawing one 3D frame took about 4 ms.
- Screen readers and physical phones were not tested; the phone layout was checked at 375 × 812.
