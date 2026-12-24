"""
Turns a request into a running engine and says where its data came from.
Used by the WebSocket stream and the REST endpoints. Everything here blocks,
so servers must call it from a worker thread.
"""
import datetime
import logging
import re
import threading
import time

import approx_ephemeris
from errors import UserError, describe, shorten
from rebound_engine import BODY_STYLES, HorizonsError, ReboundEngine, julian_date, tdb_to_iso
from time_scales import datetime_to_jd, utc_to_tdb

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
FIRST_YEAR, LAST_YEAR = 1600, 2500          # dates that can be chosen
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


def parse_date(text):
    """
    TDB Julian date of "YYYY-MM-DD" (noon) or "YYYY-MM-DDTHH:MM", both UTC and in the
    Gregorian calendar. Raises UserError.
    """
    found = isinstance(text, str) and re.fullmatch(
        r"(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d)Z?)?", text.strip(), re.ASCII)
    if not found:
        raise UserError(f"The date must look like 1969-07-20 or 1969-07-20T20:17, got {shorten(text)}")
    year, month, day, hour, minute = (int(v) if v else None for v in found.groups())
    try:
        moment = datetime.datetime(year, month, day, 12 if hour is None else hour, minute or 0)
    except ValueError:
        raise UserError(f"{text.strip()} is not a date in the calendar") from None
    if not FIRST_YEAR <= year <= LAST_YEAR:
        raise UserError(f"Dates from {FIRST_YEAR} to {LAST_YEAR} can be shown, not {year}")
    return round(utc_to_tdb(datetime_to_jd(moment)), 6)


_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august",
           "september", "october", "november", "december")
_MONTH = "(" + "|".join(f"{m[:3]}(?:{m[3:]})?" if m != "may" else m for m in _MONTHS) + r")\.?"


def date_in_text(text):
    """The full date written in a request ("solar system on 20 July 1969") as YYYY-MM-DD, or None."""
    low = text.lower()
    m = re.search(r"\b(\d{4}-\d\d-\d\d)\b", low)
    if m:
        return m.group(1)
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH},?\s+(\d{{4}})\b", low)
    day, month, year = m.groups() if m else (None, None, None)
    if not m:
        m = re.search(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", low)
        if not m:
            return None
        month, day, year = m.groups()
    number = next(i for i, name in enumerate(_MONTHS, 1) if name.startswith(month[:3]))
    return f"{year}-{number:02d}-{int(day):02d}"


def load_horizons(names, integrator="ias15", jd=None):
    """Engine with real positions at a TDB Julian date (default: now). Raises HorizonsError."""
    engine = ReboundEngine()
    engine.load_from_horizons(list(names), integrator=integrator, epoch_jd=jd or current_epoch())
    return engine


def load_scenario(scenario, source="builtin", jd=None):
    """
    Returns (engine, data_source, notices).

    data_source is {"kind", "label", "epoch"}. If Horizons cannot be reached the
    planets are placed with approximate elements and labelled as such.
    jd: TDB Julian date for scenarios that use real positions (default: now).
    """
    engine, notices, epoch = ReboundEngine(), [], None
    if "use_horizons" in scenario:
        names = list(scenario["use_horizons"])
        try:
            engine = load_horizons(names, scenario.get("integrator", "ias15"), **({"jd": jd} if jd else {}))
            source = "horizons"
        except HorizonsError as exc:
            log.warning("%s", exc)
            if not set(names) <= set(approx_ephemeris.SUPPORTED):
                raise
            jd = jd or current_epoch()
            if not approx_ephemeris.covers(jd):
                raise HorizonsError(
                    f"{exc} Without it, positions can only be estimated for the years "
                    f"{approx_ephemeris.FIRST_YEAR} to {approx_ephemeris.LAST_YEAR}.") from exc
            bodies = [{**BODY_STYLES[b["name"]], **b}
                      for b in approx_ephemeris.approximate_bodies(names, jd)]
            engine.load_scenario({**{k: v for k, v in scenario.items() if k != "use_horizons"},
                                  "units": "solar", "collisions": False, "bodies": bodies})
            source = "approximate"
            notices.append("NASA JPL Horizons could not be reached. Planet positions come from "
                           "approximate orbital elements instead, not from live NASA data.")
        engine.t_per_frame = scenario.get("t_per_frame", 0.005)
        engine.scale = scenario.get("scale", 180.0)
        epoch = tdb_to_iso(jd or current_epoch()) + " UTC"
    else:
        engine.load_scenario(scenario)
    notices += engine.warnings
    return engine, {"kind": source, "label": SOURCE_LABELS.get(source, source), "epoch": epoch}, notices


def custom_scenario(name, bodies):
    """get_scenario()-style result for bodies sent by the client. Raises ScenarioError."""
    from ai_scenario_generator import resolve_orbits
    from scenario_validator import MAX_BODIES, ScenarioError, normalize_scenario, validate_scenario
    count = len(bodies) if isinstance(bodies, list) else 0
    if count > MAX_BODIES:
        raise ScenarioError(f"Too many bodies: {count} (limit {MAX_BODIES})")
    scenario = normalize_scenario(resolve_orbits({
        "name": name, "description": f"Custom: {count} bodies", "units": "solar",
        "integrator": "ias15", "t_per_frame": 0.005, "scale": 180.0, "collisions": True,
        "bodies": bodies}))
    report = validate_scenario(scenario, auto_fix=False)      # the user's numbers are kept as given
    return {"ok": True, "scenario": scenario, "source": "editor",
            "notices": report["issues"], "orbits": report["orbits"]}


def prepare(prompt, custom_bodies=None, date=None):
    """
    Full path from request to loaded engine. `date` (see parse_date) applies to
    real planet positions; without it, a date written in the prompt is used.
    {"ok", "engine", "scenario", "source", "data_source", "notices", "frame", ...}
    or {"ok": False, "error"}. Never raises.
    """
    try:
        jd = parse_date(date) if date else None
        if custom_bodies:
            result = custom_scenario(prompt, custom_bodies)
        else:
            from ai_scenario_generator import get_scenario
            result = get_scenario(prompt)
        if not result["ok"]:
            return {"ok": False, "error": result.get("error", "Failed to generate scenario")}
        real_positions = "use_horizons" in result["scenario"]
        if real_positions and not jd and date_in_text(prompt):
            jd = parse_date(date_in_text(prompt))
        engine, data_source, notices = load_scenario(result["scenario"], result.get("source", "ai"), jd)
        if date and not real_positions:
            notices.append("The chosen date has no effect here: only the real planets have positions for a date.")
        if data_source["kind"] == "approximate":          # the built-in caption may name Horizons
            result = {**result, "scenario": {**result["scenario"], "description": APPROXIMATE_CAPTION}}
        return {**result, "engine": engine, "data_source": data_source,
                "notices": list(result.get("notices", [])) + notices, "frame": engine.get_frame()}
    except Exception as exc:
        return {"ok": False, "error": describe(exc, "The simulation could not be started.")}
