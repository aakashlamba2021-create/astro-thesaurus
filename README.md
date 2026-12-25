# 🌌 Astro Thesaurus v2.2

**AI-powered orbital dynamics simulator with RAG-enhanced chatbot**

Real-time N-body physics simulations + intelligent Q&A system for orbital mechanics.

---

## ✨ Features

- 🤖 **RAG-powered chatbot** - 1,236 documents, local LLM, numbered sources for every answer
- 🎬 **Live simulations** - REBOUND N-body engine, 30 FPS
- 🎨 **Space view** - The simulated x, y, z positions in perspective or from above, with true orbit shapes, trails and planets drawn in the browser
- ⏪ **Timeline** - Look back at any computed moment, or open another date
- 🌍 **Real NASA data** - JPL Horizons + exoplanet archive; minimum and estimated planet masses are marked
- 📅 **Positions for a date** - The planets on any date from 1600 to 2500, with steps by day, month or year
- 📈 **Charts and export** - Orbital elements and numerical errors over time; CSV and JSON files
- ✚ **Custom systems** - Your own bodies, with inclined and eccentric orbits
- ⚡ **WebSocket streaming** - Real-time bidirectional communication

---

## 🚀 Quick Start

Everything runs on your own computer. There is no account, no API key and no paid service.

**1. Get the project** (or use "Download ZIP" on the GitHub page)

```bash
git clone <address of this repository>
cd astro-thesaurus
```

**2. Install and start**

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

**3. Set up a local AI model** (optional). Written chat answers and free-form scenarios need one; see the next section.

**Prerequisites:** Python 3.11+. Everything else is optional:

| Missing | What still works |
|---|---|
| Ollama or its model | Built-in scenarios, exoplanet systems by name, plots, calculations; chat shows the source data instead of a written answer |
| `chroma_db/` (not built yet) | Everything; chat searches only the built-in notes and the bundled datasets |
| Internet | Everything except live positions; planets are placed with approximate elements and labelled so. The 3D view needs internet once to load Three.js |
| Node.js | Everything; `node server_v2.js` is only an alternative way to serve the pages on port 3000 |

A C compiler is needed only where `rebound` has no prebuilt package (e.g. Linux on ARM).

---

## 🤖 Local AI with Ollama

The AI runs only through [Ollama](https://ollama.com/download) on your computer. The project contains no
model and no key: you choose, download and run the model yourself. Ollama and its downloadable models cost
nothing, but each model has its own license.

1. Install Ollama and start it.
2. Download a model, for example `ollama pull llama3.1` (about 5 GB).
3. To use another model, set its name before starting the server:

```powershell
# Windows (PowerShell)
ollama list                              # the models you have
$env:ASTRO_MODEL = "qwen2.5-coder:7b"
.venv\Scripts\python.exe websocket_server.py
```

```bash
# Linux / macOS
ollama list
ASTRO_MODEL=qwen2.5-coder:7b python websocket_server.py
```

The status line above the chat box says whether the model was found. Answers depend on the model:
`qwen2.5-coder:7b` was tested with v2.1, the default `llama3.1` was not. For v2.2 the AI parts were tested
only with simulated model replies.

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
Six of these are also one-click examples in the empty view.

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

### Orbit Lines and Trails
Trails show where a body has been. Orbit lines show the ellipse it would follow around the main mass alone, from
its current position and speed. They are drawn only when one mass dominates, the orbit is closed and no heavier
neighbour holds the body; elsewhere the trail alone shows the motion. Both are switched in the View menu.

### Bodies
Select a body in the row under the view or in the view itself to see its distance, speed, orbit and mass. The large
portraits show what a body looks like. In the view, sizes are symbols, not to scale; distances follow the ruler.

### Auto-Scaling
The view is centred on the centre of mass and keeps a steady scale. Systems with very different orbit
sizes use a logarithmic distance scale; the view says so, and the Scale button switches between
automatic, true and logarithmic distances.

### Positions for a Date
The Date button opens a calendar with a time in UTC, steps and some notable dates. With "Stay on this date"
the planets are shown without moving until you press Play. Positions come from NASA JPL Horizons and need
internet. Without it, approximate positions are used for 1800 to 2050 and labelled so. A date also works in
the text box: "solar system on 1969-07-20".

### Charts
The Charts tab shows semi-major axis, eccentricity, inclination and period of each body over time, and the
numerical error of energy and angular momentum. Hover or tap to read values.

### Export
CSV has one row per body and time, with units in the column names. JSON has the same data with the settings of
the simulation. Long runs are thinned out evenly, to at most 3,000 times.

### Custom Systems
The Custom system button opens an editor for up to 200 bodies: mass, what the body orbits, distance,
eccentricity, inclination and the other orbit angles, with a preview of the orbits. The server computes positions and velocities.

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

- **One bar at the top:** type a system to simulate it, or a question to ask the assistant
- **Explore:** drag to turn, scroll or pinch to zoom, double-click to return. *In space* or *From above*; the View menu
  holds the scale, 3D with Three.js, orbit lines, trails and their length, labels, glow and trails coloured by speed.
  *Capture* saves a picture or a recording
- **Analyse:** charts of one body or of all bodies, a table of the orbital elements, the accuracy report, the orbit plot,
  CSV and JSON
- **Build:** your own system, one body at a time, with a preview of its starting positions
- **Ask:** the assistant. Answers with numbers show them large, with a drawing where one fits
- **Timeline at the bottom:** Play or Pause, Reset, date, speed (1 to 16×). Drag back to see an earlier computed moment;
  Play returns to the simulation. For the solar system, drag past the newest moment to load that date

**Keys:** Space play or pause, R reset, S screenshot, T trails, L labels, G glow, C speed colours, E charts and energy error,
Escape closes open menus

---

## 🔧 Configuration

Set environment variables before starting the server; defaults are in `config.py`. None of them is a password
or key. Keep private settings in your own shell or in a `.env` file, which Git ignores; the program does not
read that file by itself.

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
├── api_server.py             # Chat-only API of the retired page
├── config.py                 # Settings and environment variables
├── ai_scenario_generator.py  # Built-in, catalogue and AI scenarios
├── rebound_engine.py         # Physics wrapper
├── time_scales.py            # UTC to the time scale of NASA data and back
├── errors.py                 # Error messages in plain words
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
├── index_v2.html             # Leads to index_rebound.html; the old page is in archive/
├── server_v2.js              # Optional static file server
├── chroma_db/                 # Vector database (built locally, gitignored)
├── datasets/                  # NASA data
├── tests/                     # pytest validation suite — see VALIDATION.md
├── benchmarks/                # Reproducible integrator accuracy benchmark
├── CHANGELOG.md               # What changed in each version
├── AUDIT.md                   # Findings of the v2.1 review
└── archive/                   # The retired page and old development scripts
```

---

## 🙏 Acknowledgments

- REBOUND - Hanno Rein & Daniel Tamayo
- ChromaDB - Chroma team
- Ollama - Ollama team
- Llama 3.1 - Meta AI
- NASA JPL - Data sources
- Natural Earth - Coastlines on the drawn Earth (public domain)

---

## 📄 License

MIT License

*Status:* these words come from the original project,
[amanagarwal-28/astrotherasusv2.0](https://github.com/amanagarwal-28/astrotherasusv2.0). Neither the
version taken from there nor this one contains a LICENSE file, and this version adds no license of its own. Ask the original author
before you reuse or redistribute the code. Data, libraries and models have their own terms.

---

**Built for space enthusiasts and orbital mechanics students** 🚀
