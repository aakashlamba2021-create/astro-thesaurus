# 🌌 Astro Thesaurus v2.1

**AI-powered orbital dynamics simulator with RAG-enhanced chatbot**

Real-time N-body physics simulations + intelligent Q&A system for orbital mechanics.

---

## ✨ Features

- 🤖 **RAG-powered chatbot** - 1,236 documents, local LLM, numbered sources for every answer
- 🎬 **Live simulations** - REBOUND N-body engine, 30 FPS
- 🎨 **Advanced visualization** - Orbit trails, velocity coloring, steady auto-scaling, 3D view of real x, y, z positions
- 🌍 **Real NASA data** - JPL Horizons + exoplanet archive
- ⚡ **WebSocket streaming** - Real-time bidirectional communication

---

## 🚀 Quick Start

**Windows (PowerShell)**

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1
.venv\Scripts\python.exe rebuild_balanced.py
.venv\Scripts\python.exe websocket_server.py
```

**Linux / macOS**

```bash
./setup.sh
source .venv/bin/activate
python rebuild_balanced.py
python websocket_server.py
```

Then open **http://localhost:8000**.

For written chat answers and free-form scenarios, also install
[Ollama](https://ollama.com/download) and run `ollama pull llama3.1`.

**Prerequisites:** Python 3.11+. Everything else is optional:

| Missing | What still works |
|---|---|
| Ollama or its model | Built-in scenarios, exoplanet systems by name, plots, calculations; chat shows the source data instead of a written answer |
| `chroma_db/` (not built yet) | Everything; chat searches only the built-in notes and the bundled datasets |
| Internet | Everything except live positions; planets are placed with approximate elements and labelled so. The 3D view needs internet once to load Three.js |
| Node.js | Everything; `node server_v2.js` is only an alternative way to serve the pages on port 3000 |

A C compiler is needed only where `rebound` has no prebuilt package (e.g. Linux on ARM).

---

## 💬 Chatbot Examples

```
"What is a Hohmann transfer?"
"What's Mars's orbital period?"
"Explain Kepler's third law"
"Calculate delta-v for Earth to Mars"
"What are Lagrange points?"
```

## 🎬 Simulation Examples

**Core orbital-dynamics concepts — pattern-matched, no Ollama required, always work:**
```
"Solar system"                          — real NASA Horizons data, all 8 planets
"Hohmann transfer Earth to Mars"        — any two of the eight planets
"Lagrange point" / "Earth L2"           — L1 to L5 for Jupiter, Earth, Neptune or the Moon
"Orbital resonance 3:2"                 — any integer period ratio, via Kepler's 3rd law
"Binary star system" / "eccentric binary star"
"Earth-Moon system"
"Mars orbit" (or any single planet)     — real NASA Horizons data for that body
"Figure-8 three body", "Galilean moons of Jupiter", "Pluto-Charon"
"TRAPPIST-1", "Kepler-90", ...          — host stars in the bundled NASA Exoplanet Archive table
```
Six of these are also one-click examples in the chat panel's welcome message.

**Free-form scenarios — routed through the local LLM, need `ollama pull llama3.1`:**
```
"Red dwarf with three rocky planets"
"Black hole with 4 orbiting stars"
"Rogue star flying through a planetary system"
```
The model chooses masses, distances and eccentricities; the program computes the velocities. The
result is labelled as an AI estimate, not observational data.

---

## 📦 Tech Stack

- **Backend:** FastAPI, REBOUND, ChromaDB, Ollama
- **Frontend:** WebSocket, Canvas API, Vanilla JS
- **Data:** NASA JPL Horizons, Exoplanet Archive
- **LLM:** Llama 3.1 by default (local via Ollama; configurable)

---

## 🎨 Key Features

### Orbit Trails
Toggle to see motion history with adjustable fade length

### Auto-Scaling
The view is centred on the centre of mass and keeps a steady scale. Systems with very different orbit
sizes use a logarithmic distance scale; the view says so, and the Scale button switches between
automatic, true and logarithmic distances.

### Orbit Validation
Every orbit is classified (circular, elliptical, highly eccentric, parabolic, hyperbolic) relative to
the body it really orbits. Unusual orbits get a note, not a correction. Only AI-generated bodies that are
almost at rest, or more than 10× faster than escape speed, are changed, never when the request asks for
such motion, and each change is listed in the chat panel.

### Accuracy
The Accuracy button shows separate numbers: integration error, and difference from NASA JPL positions or
reference elements. They measure different things and are not merged into one score.

### Sources
Chat answers cite numbered sources and mark calculated values. Numbers that do not appear in the sources
are flagged.

### Z-Ordering
Stars render behind planets (no visual overlapping)

---

## 📊 Database

**1,236 documents:**
- 27 curated concepts (Kepler's laws, transfers, etc.) and 1 comet note
- 8 solar system planets
- 500 exoplanets
- 100 asteroids
- 100 Trojans
- 500 comets

Objects named in a question are also looked up directly in the full dataset files.

---

## 🎮 Controls

**Simulation:**
- ▶/⏸ Play/Pause
- 🔄 Reset
- 👁️ Trails toggle
- 💫 Glow toggle
- 🏷️ Labels toggle
- ⚡ Speed (1-16×)
- ⊙ Elements, ◉ Accuracy, ⇲ Scale, ◆ 3D
- 📷 Screenshot, 🔴 Record

**Trail Length:**
- Slider (Instant → V.Long)

---

## 🔧 Configuration

Set environment variables before starting the server; defaults are in `config.py`.

| Variable | Default | Meaning |
|---|---|---|
| `ASTRO_MODEL` | `llama3.1` | Any model installed in Ollama |
| `ASTRO_OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama address |
| `ASTRO_OLLAMA_TIMEOUT` | `120` | Seconds to wait for an answer |
| `ASTRO_HOST` / `ASTRO_PORT` | `127.0.0.1` / `8000` | `0.0.0.0` makes the server reachable from the network. It has no login |
| `ASTRO_CORS_ORIGINS` | empty | Extra page origins allowed to use the API, comma-separated |
| `ASTRO_ALLOWED_HOSTS` | empty | Host names, comma-separated, under which a network server may be opened, e.g. `mypc.lan`. `localhost` always works, and so does the IP address when `ASTRO_HOST` opens the server to the network |
| `ASTRO_CHROMA_PATH` | `chroma_db/` in the project | Database folder |

More exoplanets in the database: `python rebuild_balanced.py --exoplanets 1000`

---

## ✅ Testing & Validation

```bash
pip install -r requirements-dev.txt
pytest -m "not network"   # offline: physics, scenarios, chat, API, WebSocket, frontend checks
pytest -m network         # ground-truth tests against live NASA JPL Horizons
```

See [VALIDATION.md](VALIDATION.md) for methodology, the integrator energy-conservation
benchmark, and what these tests do (and don't) prove.

## 🐛 Common Issues

**What is running and what is missing?** Open `http://localhost:8000/api/health`, or hover over the
status line above the chat box.

**Chat shows source data instead of a written answer:** Ollama is off or the model is not installed.
The note under the answer says which, and the command that fixes it.

**A body flies away or falls in:** check the note in the chat panel. If the orbit is marked hyperbolic or
"not bound", that is the correct motion for its starting values.

**First answer is slow:** Ollama loads the model into memory on the first question.

---

## 📈 Performance

Measured on one Windows 11 laptop, as orientation only:

- Simulation: about 1 ms of physics per frame for the solar system, streamed at 30 FPS
- Document search: under 0.1 s per question, after about 2 s for the first one
- Written answers: about 15 s to a minute with a 7B model, depending mostly on the hardware
- Energy conservation: |ΔE/E| < 10⁻¹⁴ for `ias15` over 50 years — see [VALIDATION.md](VALIDATION.md).
  This is numerical error only, not agreement with the real solar system

---

## 🔒 Domain

**✅ Can simulate:**
Planets, moons, stars, asteroids, comets, black holes, neutron stars, spacecraft, exoplanets, binary systems

**❌ Cannot simulate:**
Weather, chemistry, biology, quantum mechanics, mechanical systems

---

## 🗺️ Project Structure

```
astro-thesaurus/
├── websocket_server.py       # Primary FastAPI server
├── simulation_service.py     # Request → running engine, data source labels
├── chat_service.py           # Chat answers with sources (used by both servers)
├── api_server.py             # Legacy chat-only API (index_v2.html)
├── config.py                 # Settings and environment variables
├── ai_scenario_generator.py  # Built-in, catalogue and AI scenarios
├── rebound_engine.py         # Physics wrapper
├── approx_ephemeris.py       # Planet positions when Horizons is unreachable
├── scenario_validator.py     # Input checks and orbit classification
├── orbital_accuracy.py       # Accuracy metrics
├── query_rag.py              # Document retrieval
├── catalog.py                # Exact lookups in datasets/
├── knowledge_base.py         # Curated notes
├── rebuild_balanced.py       # Builds chroma_db/
├── add_concept.py            # Adds or updates notes without a rebuild
├── intent_parser.py          # Request parsing, answer prompt
├── ollama_client.py          # All calls to Ollama
├── grounding.py              # Compares numbers in answers with the sources
├── local_access.py           # Refuses requests for foreign host names
├── index_rebound.html        # Primary frontend
├── index_v2.html             # Legacy frontend; its animation is illustrative, not REBOUND
├── server_v2.js              # Optional static file server
├── chroma_db/                 # Vector database (built locally, gitignored)
├── datasets/                  # NASA data
├── tests/                     # pytest validation suite — see VALIDATION.md
├── benchmarks/                # Reproducible integrator accuracy benchmark
├── AUDIT.md                   # Findings of the v2.1 review and open decisions
└── archive/dev-scripts/       # Superseded one-off dev/patch scripts (kept for history)
```

---

## 🙏 Acknowledgments

- REBOUND - Hanno Rein & Daniel Tamayo
- ChromaDB - Chroma team
- Ollama - Ollama team
- Llama 3.1 - Meta AI
- NASA JPL - Data sources

---

## 📄 License

MIT License

---

**Built for space enthusiasts and orbital mechanics students** 🚀
