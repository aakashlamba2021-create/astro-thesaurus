"""
Turns a request into a running engine and says where its data came from.
Used by the WebSocket stream and the REST endpoints. Everything here blocks,
so servers must call it from a worker thread.
"""
import logging
import threading
import time

import approx_ephemeris
from rebound_engine import BODY_STYLES, HorizonsError, ReboundEngine, julian_date, tdb_to_iso
from time_scales import utc_to_tdb

log = logging.getLogger(__name__)

SOLAR_SYSTEM_BODIES = ["Sun", "Mercury", "Venus", "Earth", "Mars",
                       "Jupiter", "Saturn", "Uranus", "Neptune"]
HORIZONS_REUSE_SECONDS = 3600       # how long downloaded positions are reused

SOURCE_LABELS = {
    "horizons": "NASA JPL Horizons",
    "approximate": "Approximate planetary elements (Horizons unavailable)",
    "builtin": "Built-in scenario (computed from standard formulas and values)",
    "catalog": "Published catalogue values; unknown angles are assumed",
    "ai": "AI-generated estimate, not observational data",
    "editor": "Values entered by the user",
}
APPROXIMATE_CAPTION = "Approximate planet positions, not live NASA data"

_epoch_lock = threading.Lock()
_epoch = {"jd": None, "at": 0.0}


def current_epoch():
    """
    TDB Julian date for "now", kept for an hour so repeated loads reuse the bodies
    already downloaded. The scenario always reports the epoch it really uses.
    """
    with _epoch_lock:
        if _epoch["jd"] is None or time.monotonic() - _epoch["at"] > HORIZONS_REUSE_SECONDS:
            _epoch.update(jd=round(utc_to_tdb(julian_date()), 6), at=time.monotonic())
        return _epoch["jd"]


def load_horizons(names, integrator="ias15"):
    """Engine with real positions. Raises HorizonsError."""
    engine = ReboundEngine()
    engine.load_from_horizons(list(names), integrator=integrator, epoch_jd=current_epoch())
    return engine


def load_scenario(scenario, source="builtin"):
    """
    Returns (engine, data_source, notices).

    data_source is {"kind", "label", "epoch"}. If Horizons cannot be reached the
    planets are placed with approximate elements and labelled as such.
    """
    engine, notices, epoch = ReboundEngine(), [], None
    if "use_horizons" in scenario:
        names = list(scenario["use_horizons"])
        jd = current_epoch()
        try:
            engine = load_horizons(names, scenario.get("integrator", "ias15"))
            source = "horizons"
        except HorizonsError as exc:
            log.warning("%s", exc)
            if not set(names) <= set(approx_ephemeris.SUPPORTED):
                raise
            bodies = [{**BODY_STYLES[b["name"]], **b}
                      for b in approx_ephemeris.approximate_bodies(names, jd)]
            engine.load_scenario({**{k: v for k, v in scenario.items() if k != "use_horizons"},
                                  "units": "solar", "collisions": False, "bodies": bodies})
            source = "approximate"
            notices.append("NASA JPL Horizons could not be reached. Planet positions come from "
                           "approximate orbital elements instead, not from live NASA data.")
        engine.t_per_frame = scenario.get("t_per_frame", 0.005)
        engine.scale = scenario.get("scale", 180.0)
        epoch = tdb_to_iso(jd) + " UTC"
    else:
        engine.load_scenario(scenario)
    notices += engine.warnings
    return engine, {"kind": source, "label": SOURCE_LABELS.get(source, source), "epoch": epoch}, notices


def custom_scenario(name, bodies):
    """get_scenario()-style result for bodies sent by the client. Raises ScenarioError."""
    from scenario_validator import normalize_scenario, validate_scenario
    count = len(bodies) if isinstance(bodies, list) else 0
    scenario = normalize_scenario({
        "name": name, "description": f"Custom: {count} bodies", "units": "solar",
        "integrator": "ias15", "t_per_frame": 0.005, "scale": 180.0, "collisions": True,
        "bodies": bodies})
    report = validate_scenario(scenario, auto_fix=False)      # the user's numbers are kept as given
    return {"ok": True, "scenario": scenario, "source": "editor",
            "notices": report["issues"], "orbits": report["orbits"]}


def prepare(prompt, custom_bodies=None):
    """
    Full path from request to loaded engine:
    {"ok", "engine", "scenario", "source", "data_source", "notices", "frame", ...}
    or {"ok": False, "error"}. Never raises.
    """
    try:
        if custom_bodies:
            result = custom_scenario(prompt, custom_bodies)
        else:
            from ai_scenario_generator import get_scenario
            result = get_scenario(prompt)
        if not result["ok"]:
            return {"ok": False, "error": result.get("error", "Failed to generate scenario")}
        engine, data_source, notices = load_scenario(result["scenario"], result.get("source", "ai"))
        if data_source["kind"] == "approximate":          # the built-in caption may name Horizons
            result = {**result, "scenario": {**result["scenario"], "description": APPROXIMATE_CAPTION}}
        return {**result, "engine": engine, "data_source": data_source,
                "notices": list(result.get("notices", [])) + notices, "frame": engine.get_frame()}
    except (HorizonsError, ValueError) as exc:        # ScenarioError is a ValueError
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        log.exception("Could not start %r", prompt)
        return {"ok": False, "error": f"The simulation could not be started: {exc}"}
