"""
STEP 4 — WebSocket Simulation Server
FastAPI server that:
  - Accepts any simulation request via POST /api/simulate
  - Streams live REBOUND frames via WebSocket /ws/sim
  - Runs one independent simulation per connection
  - Answers chat questions (chat_service.py)

Physics, language model and database calls run in worker threads, so one slow
request does not hold up the other clients. Settings: see config.py.
"""

import asyncio
import json
import logging
import math
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import anyio
from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import config
import simulation_service
from errors import UserError, describe, shorten
from local_access import LocalHostOnly

log = logging.getLogger("astro.server")

app = FastAPI(title="Astro Thesaurus — REBOUND Server")
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS,
                   allow_origin_regex=config.LOCAL_ORIGIN_REGEX,
                   allow_methods=["*"], allow_headers=["*"])
app.add_middleware(LocalHostOnly)       # added last, so it runs first

_BASE = os.path.dirname(os.path.abspath(__file__))

MAX_PROMPT_CHARS = 2000
MAX_CHAT_CHARS = 20_000                     # chat_service answers the first 2,000
MAX_WS_MESSAGE_CHARS = 200_000
# Refused by the WebSocket library before the message is in memory. A character
# takes up to 4 bytes, so every message within MAX_WS_MESSAGE_CHARS gets through.
MAX_WS_MESSAGE_BYTES = 4 * MAX_WS_MESSAGE_CHARS
SAMPLE_SECONDS = 0.1                        # chart data at most this often
MAX_QUEUED_MESSAGES = 32                    # per connection; a faster client has to wait
NOTHING_RUNNING = "Nothing is running"      # the page looks for this text

# Preparing a scenario can wait minutes for the language model or for NASA. It has
# its own threads, so it cannot use up the ones that advance running simulations.
_PREPARE_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="prepare")
# Per connection: the current request, and one that was replaced or cancelled but
# cannot be interrupted. Of any further requests only the newest is kept.
MAX_PREPARING = 2
# Slow REST calls share this many threads and leave the rest for /api/health etc.
_slow_calls = anyio.CapacityLimiter(16)


async def _run_slow(function, *args):
    return await anyio.to_thread.run_sync(function, *args, limiter=_slow_calls)


@app.get("/")
@app.get("/index_rebound.html")
async def serve_ui():
    return FileResponse(os.path.join(_BASE, "index_rebound.html"))


@app.get("/index_v2.html")
async def retired_page():
    """The older page was retired; its address leads to the current one."""
    return RedirectResponse("/")


def get_rag_doc_count() -> int:
    """Live document count, 0 when the database is not built."""
    import query_rag
    return query_rag.status()["documents"]


# ── REQUEST MODELS ────────────────────────────────────────────

class SimRequest(BaseModel):
    prompt: str = Field(max_length=MAX_PROMPT_CHARS)     # "simulate a hot Jupiter system"
    frames_per_second: int = Field(30, ge=1, le=120)
    steps_per_frame: int = Field(2, ge=1, le=100)        # physics steps between frames


class ChatRequest(BaseModel):
    message: str = Field(max_length=MAX_CHAT_CHARS)


# ── ERRORS OF THE REST API ────────────────────────────────────

@app.exception_handler(RequestValidationError)
async def _invalid_request(_, exc):
    """"error" is for people; "detail" keeps FastAPI's usual list for programs."""
    parts = []
    for problem in exc.errors()[:3]:
        field = str(problem["loc"][-1]) if problem.get("loc") else "request"
        parts.append("The request is not valid JSON" if problem.get("type") == "json_invalid"
                     else f"{field}: {problem.get('msg', 'invalid value')}")
    detail = [{k: v for k, v in p.items() if k not in ("input", "ctx", "url")} for p in exc.errors()]
    return JSONResponse({"error": "; ".join(parts), "detail": jsonable_encoder(detail)}, status_code=422)


@app.exception_handler(Exception)
async def _unexpected_error(_, exc):
    return JSONResponse({"error": describe(exc, "The server could not complete this request.")}, status_code=500)


# ── WEBSOCKET SIMULATION STREAM ───────────────────────────────

def _finite(value, label, low, high):
    """A number from the client limited to [low, high]. Raises UserError."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise UserError(f"{label} must be a number")
    try:
        number = float(value)
    except (ValueError, OverflowError):
        raise UserError(f"{label} must be a number") from None
    if not math.isfinite(number) or number <= 0:
        raise UserError(f"{label} must be greater than 0")
    return min(max(number, low), high)


def _origin_allowed(websocket):
    """Browsers do not apply CORS to WebSockets, so other sites are refused here."""
    origin = websocket.headers.get("origin")
    if origin is None:                      # not a browser
        return True
    origin = origin.rstrip("/")
    same_host = origin.split("://")[-1] == websocket.headers.get("host")
    return bool(same_host or origin in config.CORS_ORIGINS or "*" in config.CORS_ORIGINS
                or re.fullmatch(config.LOCAL_ORIGIN_REGEX, origin))


class ClientGone(Exception):
    """The connection closed while something was being sent."""


class SimulationSession:
    """One client connection and its simulation."""

    def __init__(self, websocket):
        self.ws = websocket
        # Results of background work are few and always accepted. Messages from the
        # client take one of these places first, so a flood waits in the network.
        self.inbox = asyncio.Queue()
        self.places = asyncio.Semaphore(MAX_QUEUED_MESSAGES)
        self.engine = None
        self.playing = False
        self.speed = 1.0
        self.fps = 30.0
        self.steps_per_frame = 2
        self.loading = 0            # number of the newest start request
        self.next_frame = 0.0
        self.preparing = 0          # start requests occupying a thread
        self.waiting = None         # newest start request without a thread yet
        self.tasks = set()
        self.start_paused = False
        self.next_sample = 0.0      # when the next frame with chart data is due
        self.checking = None        # number of the start whose accuracy is being checked

    async def send(self, kind, **fields):
        text = json.dumps({"type": kind, **fields})
        try:
            await self.ws.send_text(text)
        except (WebSocketDisconnect, RuntimeError) as exc:
            raise ClientGone from exc

    async def run(self):
        reader = asyncio.create_task(self._read())
        try:
            while True:
                item = await self._next_item()
                if item is None:
                    await self._send_next_frame()
                elif item[0] == "closed":
                    break
                elif item[0] == "accuracy":
                    if item[1] == self.loading:       # otherwise about a simulation that is gone
                        self.checking = None
                        await self.send("accuracy", data=item[2])
                elif item[0] == "loaded":
                    if item[1] == self.loading:       # otherwise replaced or stopped meanwhile
                        await self._loaded(item[2])
                else:
                    self.places.release()
                    await self._handle_safely(item[1])
        except ClientGone:
            pass
        finally:
            reader.cancel()
            for task in self.tasks:
                task.cancel()

    async def _read(self):
        try:
            while True:
                await self.places.acquire()
                self.inbox.put_nowait(("message", await self.ws.receive_text()))
        except Exception:           # disconnected, or not a text message
            self.inbox.put_nowait(("closed", None))

    async def _next_item(self):
        """The next thing to handle, or None when a frame is due."""
        if not (self.playing and self.engine):
            return await self.inbox.get()
        if not self.inbox.empty():
            return self.inbox.get_nowait()
        delay = self.next_frame - time.monotonic()
        if delay <= 0:
            return None
        try:
            return await asyncio.wait_for(self.inbox.get(), delay)
        except asyncio.TimeoutError:
            return None

    async def _handle_safely(self, raw):
        """A bad message gets an error reply; the connection stays usable."""
        try:
            if len(raw) > MAX_WS_MESSAGE_CHARS:
                raise UserError("Message too large")
            try:
                msg = json.loads(raw)
            except (ValueError, RecursionError):
                raise UserError("Message is not valid JSON") from None
            if not isinstance(msg, dict):
                raise UserError("Message must be a JSON object")
            await self._handle(msg)
        except ClientGone:
            raise
        except Exception as exc:
            await self.send("error", message=describe(exc, "The request could not be carried out."))

    async def _handle(self, msg):
        action = msg.get("action", "")

        if action == "start":
            await self._start(msg)

        elif action == "pause":
            self.playing = False
            await self.send("status", message="Paused")

        elif action in ("resume", "reset", "get_elements", "get_accuracy") and not self.engine:
            await self.send("status", message=NOTHING_RUNNING)

        elif action == "resume":
            self.playing = True
            self.next_frame = time.monotonic()
            await self.send("status", message="Resumed")

        elif action == "reset":
            self.playing = False
            self.engine.reset()
            await self.send("frame", data=self._with_sample(self.engine, self.engine.get_frame()))
            await self.send("status", message="Reset")

        elif action == "set_speed":
            speed = _finite(msg.get("multiplier", 1.0), "multiplier", 0.01, 100)
            if self.engine:
                self.engine.t_per_frame *= speed / self.speed
            self.speed = speed

        elif action == "stop":
            self.playing = False
            self.engine = None
            self.loading += 1
            self.waiting = None
            await self.send("status", message="Stopped")

        elif action == "get_elements":
            await self.send("elements", data=self.engine.get_orbital_elements())

        elif action == "get_accuracy":
            if self.checking != self.loading:
                # May query Horizons for several seconds, so it gets its own
                # copy and the simulation keeps running
                self.checking = self.loading
                self._background(self._check_accuracy(self.loading, self.engine.snapshot()))

        else:
            raise UserError(f"Unknown action {shorten(action)}")

    async def _start(self, msg):
        prompt = msg.get("prompt", "solar system")
        if not isinstance(prompt, str) or len(prompt) > MAX_PROMPT_CHARS:
            raise UserError(f"prompt must be text of at most {MAX_PROMPT_CHARS} characters")
        self.fps = _finite(msg.get("fps", 30), "fps", 1, 60)
        self.steps_per_frame = max(1, round(
            _finite(msg.get("steps_per_frame", 2), "steps_per_frame", 1, 100)))
        date, paused = msg.get("date"), msg.get("paused", False)
        if date is not None:
            simulation_service.parse_date(date)         # refused before anything is stopped
        if not isinstance(paused, bool):
            raise UserError("paused must be true or false")
        self.start_paused = paused
        self.playing = False
        self.engine = None
        self.loading += 1
        await self.send("status", message=f"Generating scenario: {prompt}")
        self.waiting = (self.loading, prompt, msg.get("custom_bodies"), *([date] if date else []))
        self._prepare_waiting()

    def _prepare_waiting(self):
        if self.waiting and self.preparing < MAX_PREPARING:
            request, self.waiting = self.waiting, None
            self.preparing += 1
            self._background(self._prepare(*request))

    async def _prepare(self, number, *request):
        try:
            result = await asyncio.get_running_loop().run_in_executor(
                _PREPARE_POOL, simulation_service.prepare, *request)
        except Exception as exc:
            result = {"ok": False, "error": describe(exc, "The simulation could not be started.")}
        try:
            self.inbox.put_nowait(("loaded", number, result))
        finally:
            self.preparing -= 1
            self._prepare_waiting()

    def _background(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _check_accuracy(self, number, engine):
        from orbital_accuracy import compute_accuracy
        try:
            report = await _run_slow(compute_accuracy, engine)
        except Exception as exc:
            report = {"error": describe(exc, "The accuracy could not be checked."), "metrics": {}}
        self.inbox.put_nowait(("accuracy", number, report))

    async def _loaded(self, result):
        if not result["ok"]:
            await self.send("error", message=result["error"])
            return
        scenario, engine = result["scenario"], result["engine"]
        await self.send("status", message=f"Loading simulation: {scenario.get('name', '?')}")
        engine.t_per_frame *= self.speed
        self.engine = engine
        data = {
            "name":        scenario.get("name", "Simulation"),
            "description": scenario.get("description", ""),
            "integrator":  scenario.get("integrator", "ias15"),
            "N":           engine.sim.N,
            "scale":       engine.scale,
            "bodies_meta": engine.body_info,
            "units":       scenario.get("units", "solar"),
            "data_source": result["data_source"],
            "notices":     result["notices"],
            "orbits":      result.get("orbits", []),
            "modifications": result.get("modifications", []),
            "paused":      self.start_paused,
        }
        await self.send("scenario", source=result.get("source", "ai"), data=data)
        await self.send("frame", data=self._with_sample(engine, result["frame"]))
        self.playing = not self.start_paused
        self.next_frame = time.monotonic() + 1.0 / self.fps

    def _with_sample(self, engine, frame):
        """
        Adds the chart data ("sample") to a frame. Elements take longer to
        compute for many bodies, so samples may use at most 5% of the time.
        """
        started = time.monotonic()
        frame["sample"] = engine.get_sample()
        now = time.monotonic()
        self.next_sample = now + max(SAMPLE_SECONDS, 20 * (now - started))
        return frame

    def _advance(self, engine):
        frame = engine.step(self.steps_per_frame)
        return self._with_sample(engine, frame) if time.monotonic() >= self.next_sample else frame

    async def _send_next_frame(self):
        try:
            frame = await asyncio.to_thread(self._advance, self.engine)
        except Exception as exc:
            self.playing = False
            await self.send("error", message="Simulation error: " + describe(
                exc, "the calculation stopped unexpectedly."))
            return
        await self.send("frame", data=frame)
        # Keep to the frame rate; after a slow step do not try to catch up
        self.next_frame = max(self.next_frame + 1.0 / self.fps, time.monotonic())


@app.websocket("/ws/sim")
async def websocket_sim(websocket: WebSocket):
    """
    WebSocket endpoint for live simulation streaming.

    Protocol:
      CLIENT → SERVER: JSON with action
        {"action": "start", "prompt": "hot jupiter system", "fps": 30, "steps_per_frame": 2}
             optional "custom_bodies": [{name, mass, x, y, vx, vy, ...}], or with "orbit":
                 {around, a, e, inclination_deg, node_deg, periapsis_deg, anomaly_deg}
             optional "date": "1969-07-20" or "1969-07-20T20:17" (UTC), for real planet positions
             optional "paused": true to show the starting positions only
        {"action": "pause"}
        {"action": "resume"}
        {"action": "reset"}
        {"action": "stop"}
        {"action": "set_speed", "multiplier": 2.0}
        {"action": "get_elements"}
        {"action": "get_accuracy"}

      SERVER → CLIENT:
        {"type": "scenario", "source": "...", "data": {name, description, N, integrator, scale,
             bodies_meta[], units, data_source, notices[], orbits[], modifications[], paused}}
        {"type": "frame",    "data": {t, N, bodies[], energy_drift, collision, events[]?, sample?}}
             sample, about 10 times a second: {momentum_drift, elements[]} for charts and export
        {"type": "elements", "data": [...]}
        {"type": "accuracy", "data": {...}}
        {"type": "error",    "message": "..."}      the connection stays open
        {"type": "status",   "message": "Generating scenario..."}
             "Nothing is running" answers an action that needs a simulation

    A new "start" or a "stop" cancels a scenario that is still being prepared.
    """
    if not _origin_allowed(websocket):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    await SimulationSession(websocket).run()


# ── REST ENDPOINTS ────────────────────────────────────────────

@app.post("/api/simulate")
async def simulate_once(req: SimRequest):
    """
    Non-streaming: generate scenario + compute N frames, return all at once.
    Useful for generating trajectory plots without WebSocket.
    """
    return await _run_slow(_simulate_once, req)


def _simulate_once(req):
    result = simulation_service.prepare(req.prompt)
    if not result["ok"]:
        return JSONResponse({"error": result["error"]}, status_code=400)
    engine = result["engine"]
    n_frames = min(req.frames_per_second * 5, 300)      # 5 seconds of simulation
    deadline = time.monotonic() + 60
    frames, notices = [], list(result["notices"])
    try:
        for _ in range(n_frames):
            frames.append(engine.step(req.steps_per_frame))
            if time.monotonic() > deadline:
                notices.append(f"Stopped after {len(frames)} of {n_frames} frames: time limit")
                break
    except Exception as exc:
        notices.append(f"Stopped after {len(frames)} of {n_frames} frames: "
                       + describe(exc, "the calculation stopped unexpectedly."))
    return {
        "scenario": result["scenario"],
        "source":   result.get("source", "ai"),
        "frames":   frames,
        "elements": engine.get_orbital_elements(),
        "data_source": result["data_source"],
        "notices":  notices,
    }


@app.post("/api/chat")
async def chat(req: ChatRequest):
    """
    Answer a question. Returns text, plot, data, intent and sim_prompt, plus
    sources, answer_type, model and notes (see chat_service.py).
    """
    return await _run_slow(_chat, req.message)


def _chat(message):
    import chat_service
    return chat_service.answer(message)


@app.get("/api/health")
def health():
    """Always 200 while the server runs; the fields say which parts are usable."""
    import ollama_client
    import query_rag
    try:
        import rebound
        rb_ver = rebound.__version__
    except Exception:
        rb_ver = "not installed"
    rag, llm = query_rag.status(), ollama_client.status()
    return {
        "status": "online",
        "rebound": rb_ver,
        "model": config.MODEL,
        "rag_docs": rag["documents"],
        "rag_ready": rag["ready"],
        "ollama": llm["running"],
        "model_installed": llm["model_installed"],
        "messages": [m for m in (rag["message"], llm["message"]) if m],
    }


@app.get("/api/accuracy")
async def accuracy_check(years: float = Query(0.0, ge=0, le=1000, allow_inf_nan=False)):
    """
    Load the solar system from NASA JPL Horizons, optionally integrate
    forward `years` years, then compare orbital elements against known
    reference values.

    ?years=N  — integration time before measuring (default 0, at most 1000)
    """
    return await _run_slow(_accuracy_check, years)


def _accuracy_check(years):
    try:
        from orbital_accuracy import compute_accuracy
        engine = simulation_service.load_horizons(simulation_service.SOLAR_SYSTEM_BODIES)
        if years > 0:
            engine.sim.integrate(years)
        report = compute_accuracy(engine)
        report["integration_years"] = years
        return report
    except Exception as e:
        return JSONResponse({"error": describe(e, "The accuracy could not be checked.")}, status_code=500)


@app.get("/api/horizons")
async def horizons_scenario(date: str | None = Query(None, max_length=20)):
    """
    Return a scenario dict built from NASA JPL Horizons data.

    ?date=1969-07-20 or 1969-07-20T20:17 (UTC) — default: now
    """
    try:
        jd = simulation_service.parse_date(date) if date else None
    except UserError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=422)
    return await _run_slow(_horizons_scenario, jd)


def _horizons_scenario(jd=None):
    try:
        engine = simulation_service.load_horizons(simulation_service.SOLAR_SYSTEM_BODIES, jd=jd)
        from rebound_engine import tdb_to_iso
        epoch = tdb_to_iso(engine._epoch_jd) + " UTC"
        frame = engine.get_frame()
        bodies = [{k: b[k] for k in ("name", "mass", "x", "y", "z", "vx", "vy", "vz",
                                     "color", "radius", "type")} for b in frame["bodies"]]
        return {
            "ok": True,
            "scenario": {
                "name":        "Solar System — " + ("NASA Data" if jd else "Live NASA Data"),
                "description": f"Real positions from NASA JPL Horizons ({epoch})",
                "units":       "solar",
                "integrator":  "ias15",
                "t_per_frame": 0.005,
                "scale":       45.0,
                "collisions":  False,
                "epoch":       epoch,
                "bodies":      bodies,
            }
        }
    except Exception as e:
        return JSONResponse({"ok": False, "error": describe(e, "NASA data could not be loaded.")}, status_code=500)


@app.get("/api/examples")
async def examples():
    """Return example simulation prompts for the UI."""
    return {"examples": [
        "Simulate the real solar system",
        "Two neutron stars spiraling together",
        "TRAPPIST-1 system with 7 planets",
        "Hot Jupiter with a super-Earth",
        "Alpha Centauri triple star system",
        "Black hole with 5 orbiting stars",
        "Earth-Moon system",
        "Rogue star flying through a planetary system",
        "Four equal mass stars in a chaotic dance",
        "Protoplanetary disk with 15 planetesimals",
        "Pluto-Charon binary system",
        "Saturn with its rings and moons",
        "A comet on Halley-like orbit",
        "Jupiter's Galilean moons",
        "Pulsar with companion star",
    ]}


if __name__ == "__main__":
    import uvicorn
    if hasattr(sys.stdout, "reconfigure"):      # the banner breaks redirected output on Windows
        sys.stdout.reconfigure(errors="replace")
    print("\n  ╔══════════════════════════════════════════╗")
    print("  ║   ASTRO THESAURUS — REBOUND Server       ║")
    print("  ╚══════════════════════════════════════════╝")
    print(f"     App:  http://localhost:{config.PORT}")
    print(f"     WS:   ws://localhost:{config.PORT}/ws/sim\n")
    uvicorn.run(app, host=config.HOST, port=config.PORT, reload=False,
                ws_max_size=MAX_WS_MESSAGE_BYTES, ws_max_queue=MAX_QUEUED_MESSAGES)
