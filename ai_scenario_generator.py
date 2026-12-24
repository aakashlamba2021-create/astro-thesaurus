"""
Turns a request in plain English into a simulation scenario.

Order of preference, most trustworthy first:
  1. Built-in scenarios computed from analytic formulas or published data
  2. NASA JPL Horizons for real planets
  3. Exoplanet systems built from the bundled NASA Exoplanet Archive data
  4. The local language model, whose output is checked by scenario_validator

get_scenario() returns {"ok", "scenario", "source", "notices"}; `source` is
"builtin", "catalog" or "ai", and `notices` explains assumptions and changes.
"""

import copy
import logging
import math
import re

import catalog
import config
import ollama_client
from errors import describe, shorten
from intent_parser import is_transfer_request, physical_transfer, transfer_endpoints
from orbital_physics import G_REBOUND, barycentre
from scenario_validator import ScenarioError, _number, normalize_scenario, validate_scenario

log = logging.getLogger(__name__)

OLLAMA_URL = f"{config.OLLAMA_BASE}/api/generate"
MODEL = config.MODEL        # set ASTRO_MODEL to use another Ollama model

SCENARIO_SYSTEM_PROMPT = """You are a physics simulation expert. Convert any user request into a REBOUND N-body simulation.

Return ONLY valid JSON. No explanation. No markdown. Just the JSON object.

HOW TO PLACE BODIES
Give every body that orbits something an "orbit" object. The program computes its position and velocity:
  "around": name of the body it orbits, or a list of names to orbit their common centre
  "a": semi-major axis in AU (average distance)
  "e": eccentricity, 0 = circle, 0.02-0.1 = slightly eccentric, 0.5-0.97 = very elongated. Must be below 1
  "inclination_deg": tilt of the orbit, usually 0
The central body has no "orbit" and no position. A moon orbits its planet. The second star of a binary
orbits the first star.
Only for flybys, collision courses, escaping or free-falling bodies: leave out "orbit" and give
"x", "y" (AU) and "vx", "vy" (AU per year) instead. Escape speed at distance r from mass M is 8.89*sqrt(M/r).

TYPICAL VALUES: Sun 1.0, red dwarf 0.1-0.5, neutron star 1.4, Jupiter 0.00095, Neptune 0.00005,
Earth 0.000003, Mars 0.0000003, Moon 0.00000004 solar masses. Hot Jupiter a = 0.05 AU. Moon a = 0.00257 AU.
Keep collisions, escapes and chaos if the user asks for them.

JSON FORMAT:
{
  "name": "Short name",
  "description": "One line description",
  "units": "solar",
  "integrator": "ias15",
  "t_per_frame": 0.005,
  "scale": 180,
  "bodies": [
    {"name": "Star", "mass": 1.0, "color": "#fff200", "radius": 15, "type": "star"},
    {"name": "Planet b", "mass": 0.000003, "orbit": {"around": "Star", "a": 1.0, "e": 0.03},
     "color": "#4fffb0", "radius": 6, "type": "planet"},
    {"name": "Moon of b", "mass": 0.00000004, "orbit": {"around": "Planet b", "a": 0.00257, "e": 0.05},
     "color": "#cccccc", "radius": 3, "type": "moon"}
  ]
}

UNITS: always use "solar" (AU, years, solar masses).
INTEGRATOR: "ias15" (safe default), "whfast" (fast planetary systems), "mercurius" (close encounters)
T_PER_FRAME: 0.001-0.003 (fast), 0.003-0.008 (medium), 0.01-0.05 (slow)
SCALE: 180 (inner system), 50 (full solar system), 400 (tight systems), 20 (wide systems)

BODY TYPES: "star", "planet", "debris", "blackhole", "neutron", "dwarf", "giant", "moon", "comet", "spacecraft"

COLOR GUIDE:
- Yellow star: "#fff200"   Blue star: "#aaddff"   Red star: "#ff4444"
- Earth-like: "#4fffb0"    Mars-like: "#ff6b35"   Gas giant: "#c88b3a"
- Black hole: "#220022"    Moon: "#cccccc"        Comet: "#aaddff"
"""

def _to_space(p, q, node, periapsis, inclination):
    """Orbital plane (p towards periapsis) -> x, y, z."""
    u = p * math.cos(periapsis) - q * math.sin(periapsis)
    w = p * math.sin(periapsis) + q * math.cos(periapsis)
    return (u * math.cos(node) - w * math.sin(node) * math.cos(inclination),
            u * math.sin(node) + w * math.cos(node) * math.cos(inclination),
            w * math.sin(inclination))


def resolve_orbits(scenario: dict) -> dict:
    """
    Replace each body's "orbit" (a, e, around) by the position and velocity at
    periapsis. Bodies without one keep their coordinates. Raises ScenarioError.

    The editor also gives directions, all in degrees: node_deg (longitude of the
    ascending node), periapsis_deg (argument of periapsis) and anomaly_deg (true
    anomaly, the position along the orbit).
    """
    raw = scenario.get("bodies") if isinstance(scenario, dict) else None
    if not isinstance(raw, list) or not all(isinstance(b, dict) for b in raw):
        return scenario                      # normalize_scenario explains what is wrong
    if not any(b.get("orbit") for b in raw):
        return scenario
    names = [str(b.get("name")) for b in raw]
    masses = [_number(b.get("mass"), 0.0, f"{n}: mass", 0.0, 1e12) for n, b in zip(names, raw)]
    done, active, periods = {}, set(), []

    def place(i):
        if i in done:
            return done[i]
        body, orbit = dict(raw[i]), raw[i].get("orbit")
        body.pop("orbit", None)
        if orbit:
            if not isinstance(orbit, dict):
                raise ScenarioError(f"{names[i]}: orbit must be an object")
            if i in active:
                raise ScenarioError(f"{names[i]} orbits itself through other bodies")
            active.add(i)
            around = orbit.get("around") or names[max(range(len(raw)), key=masses.__getitem__)]
            hosts = around if isinstance(around, list) else [around]
            missing = [h for h in hosts if str(h) not in names]
            if missing or names[i] in map(str, hosts):
                raise ScenarioError(f"{names[i]} orbits {shorten(missing[0] if missing else 'itself')}, "
                                    "which is not another body in the list")
            centre = barycentre([place(names.index(str(h))) for h in hosts], range(len(hosts)))
            if centre is None:
                raise ScenarioError(f"{names[i]} orbits something without mass")
            a = _number(orbit.get("a"), None, f"{names[i]}: a", 1e-9, 1e6)
            e = _number(orbit.get("e"), 0.0, f"{names[i]}: e", 0.0, 0.999)
            if a is None:
                raise ScenarioError(f"{names[i]}: the orbit has no semi-major axis a")
            inc = math.radians(_number(orbit.get("inclination_deg"), 0.0, f"{names[i]}: inclination", -360, 360))
            mu = G_REBOUND * (centre["mass"] + masses[i])
            # Without a direction, bodies are spread by the golden angle so they do not start lined up
            node, peri, anomaly = (
                math.radians(_number(orbit.get(key), default, f"{names[i]}: {label}", -360, 360))
                for key, default, label in (("node_deg", math.degrees(math.radians(137.508 * i) % math.tau), "node"),
                                            ("periapsis_deg", 0.0, "argument of periapsis"),
                                            ("anomaly_deg", 0.0, "position on the orbit")))
            r, k = a * (1 - e * e) / (1 + e * math.cos(anomaly)), math.sqrt(mu / (a * (1 - e * e)))
            in_plane = ((r * math.cos(anomaly), r * math.sin(anomaly)),
                        (-k * math.sin(anomaly), k * (e + math.cos(anomaly))))
            (x, y, z), (vx, vy, vz) = (_to_space(p, q, node, peri, inc) for p, q in in_plane)
            body.update(x=centre["x"] + x, y=centre["y"] + y, z=centre["z"] + z,
                        vx=centre["vx"] + vx, vy=centre["vy"] + vy, vz=centre["vz"] + vz)
            periods.append(2 * math.pi * math.sqrt(a ** 3 / mu))
            active.discard(i)
        else:
            for key in ("x", "y", "z", "vx", "vy", "vz"):
                body[key] = _number(body.get(key), 0.0, f"{names[i]}: {key}", -1e9, 1e9)
        body["mass"] = masses[i]
        done[i] = body
        return body

    bodies = [place(i) for i in range(len(raw))]
    # The model cannot judge the time scale; one inner orbit takes about four seconds
    return {**scenario, "bodies": bodies, "t_per_frame": min(periods) / 120}


def generate_scenario_from_text(user_input: str) -> dict:
    """Ask the language model for a scenario, then clean and check it."""
    prompt = f"User wants to simulate: {user_input}\n\nGenerate the JSON:"
    problem = None
    for _ in range(2):          # one retry, telling the model what was wrong
        request = prompt if problem is None else \
            f"{prompt}\n\nYour previous answer was rejected: {problem}. Return corrected JSON."
        try:
            raw = ollama_client.generate(request, SCENARIO_SYSTEM_PROMPT,
                                         json_mode=True, num_predict=4000)
        except ollama_client.OllamaError as exc:
            hint = "" if exc.kind == "timeout" else \
                " The built-in scenarios (solar system, Hohmann transfer, Lagrange points, " \
                "binary stars, exoplanet systems by name) work without it."
            return {"ok": False, "error": f"This request needs the language model. {exc}.{hint}",
                    "raw": ""}
        try:
            scenario = normalize_scenario(resolve_orbits(ollama_client.extract_json(raw)))
            break
        except ValueError as exc:       # bad JSON or ScenarioError
            problem = str(exc)
            log.warning("Rejected generated scenario: %s", problem)
    else:
        return {"ok": False, "raw": raw,
                "error": f"The language model did not produce a usable scenario ({problem}). "
                         "Try describing the system more simply."}

    report = validate_scenario(scenario, auto_fix=True, request=user_input)
    notices = ["AI-generated: masses, distances and speeds are the model's estimates, "
               "not observational data."]
    notices += [m["message"] for m in report["modifications"]]
    changed = {m["body"] for m in report["modifications"]}
    notices += [i for i in report["issues"] if not any(i.startswith(f"{b} ") for b in changed)]
    result = {"ok": True, "scenario": report["scenario"], "notices": notices,
              "orbits": report["orbits"]}
    if report["modifications"]:
        result["original_scenario"] = report["original_scenario"]
        result["modifications"] = report["modifications"]
    return result


# ── SYSTEMS BUILT FROM PUBLISHED ORBITAL DATA ─────────────────

AU_KM = 149_597_870.7
MSUN_KG = 1.98841e30


def system_from_elements(name, description, central, members, scale=180.0):
    """
    Coplanar system from semi-major axes and eccentricities.

    members: dicts with name, mass (Msun), a (AU), e and display fields. Each
    starts at periapsis; directions are spread by the golden angle so bodies do
    not start lined up. Only shape and period are real, not current positions.
    """
    G = G_REBOUND
    bodies, interior = [dict(central, x=0.0, y=0.0, vx=0.0, vy=0.0)], central["mass"]
    periods = []
    for i, m in enumerate(sorted(members, key=lambda m: m["a"])):
        a, e, mu = m["a"], m["e"], G * (interior + m["mass"])
        r, v = a * (1 - e), math.sqrt(mu / a * (1 + e) / (1 - e))
        angle = math.radians(137.508 * i)
        bodies.append({
            **{k: m[k] for k in ("name", "mass", "color", "radius", "type")},
            "x": r * math.cos(angle), "y": r * math.sin(angle),
            "vx": -v * math.sin(angle), "vy": v * math.cos(angle)})
        periods.append(2 * math.pi * math.sqrt(a ** 3 / mu))
        interior += m["mass"]
    return {
        "name": name, "description": description, "units": "solar", "integrator": "ias15",
        "t_per_frame": min(periods) / 120, "scale": scale, "collisions": False, "bodies": bodies,
        "assumptions": ["Orbits are drawn in one plane, and starting positions along each "
                        "orbit are arbitrary, not current ones"],
    }


def get_earth_moon_scenario():
    """Earth-Moon with the real mean distance, eccentricity and both masses."""
    m_earth, m_moon = 3.003e-6, 3.694e-8
    a, e = 384_400 / AU_KM, 0.0549
    scenario = system_from_elements(
        "Earth-Moon System", "",
        {"name": "Earth", "mass": m_earth, "color": "#4fffb0", "radius": 14, "type": "planet"},
        [{"name": "Moon", "mass": m_moon, "a": a, "e": e,
          "color": "#cccccc", "radius": 7, "type": "moon"}], scale=3000)
    days = math.sqrt(a ** 3 / (m_earth + m_moon)) * 365.25
    scenario["description"] = f"Earth and Moon (T={days:.1f} days, e={e})"
    scenario["t_per_frame"] = 0.0002
    scenario["assumptions"] = ["The Sun's pull on the Moon is not included"]
    return scenario


# Semi-major axis (km), eccentricity, mass (kg). Source: NASA/JPL planetary
# satellite mean elements and physical parameters.
MOON_SYSTEMS = {
    "Jupiter": {
        "name": "Jupiter and the Galilean Moons", "mass": 1.89813e27,
        "color": "#c88b3a", "type": "planet",
        "moons": [("Io", 421_800, 0.0041, 8.932e22, "#f5d76e"),
                  ("Europa", 671_100, 0.0094, 4.800e22, "#d9e4ec"),
                  ("Ganymede", 1_070_400, 0.0013, 1.4819e23, "#b9a48c"),
                  ("Callisto", 1_882_700, 0.0074, 1.0759e23, "#8c8174")]},
    "Saturn": {
        "name": "Saturn and its Major Moons", "mass": 5.6834e26,
        "color": "#e4d191", "type": "planet",
        "moons": [("Mimas", 185_540, 0.0196, 3.75e19, "#b5b5b5"),
                  ("Enceladus", 238_040, 0.0047, 1.08e20, "#ffffff"),
                  ("Tethys", 294_670, 0.0001, 6.17e20, "#dddddd"),
                  ("Dione", 377_420, 0.0022, 1.095e21, "#cccccc"),
                  ("Rhea", 527_070, 0.0010, 2.307e21, "#c2b8a3"),
                  ("Titan", 1_221_870, 0.0288, 1.3452e23, "#e8a33d"),
                  ("Iapetus", 3_560_840, 0.0283, 1.806e21, "#9c8f80")]},
    "Pluto": {
        "name": "Pluto-Charon System", "mass": 1.3025e22,
        "color": "#c9a87c", "type": "dwarf",
        "moons": [("Charon", 19_596, 0.0002, 1.5897e21, "#b5b5b5")]},
}


def moon_system(planet):
    data = MOON_SYSTEMS[planet]
    scenario = system_from_elements(
        data["name"], f"{len(data['moons'])} moon(s) with real distances, eccentricities and masses",
        {"name": planet, "mass": data["mass"] / MSUN_KG, "color": data["color"],
         "radius": 14, "type": data["type"]},
        [{"name": n, "mass": kg / MSUN_KG, "a": km / AU_KM, "e": e, "color": c,
          "radius": 5, "type": "moon"} for n, km, e, kg, c in data["moons"]])
    if planet == "Saturn":
        scenario["assumptions"].append("The rings are not simulated")
    return scenario


_PLANET_COLORS = ["#4fffb0", "#ff6b35", "#44aaff", "#e8cda0", "#bf7fff", "#c88b3a",
                  "#7de8e8", "#ff8fc7"]


_MASS_NOTICES = {
    "minimum": "Minimum masses, the true masses may be larger",
    "upper limit": "Upper limits used as masses, the true masses may be smaller",
    "from radius": "Masses estimated from the radius, not measured",
    "unknown": "Not known whether these are measured or minimum masses",
}


def exoplanet_system(rows):
    """Scenario for one host star from NASA Exoplanet Archive rows, or None."""
    host = rows[0]["hostname"]
    star_mass = next((m for m in (catalog.number(r, "st_mass") for r in rows) if m), None)
    usable = [r for r in rows if catalog.number(r, "pl_orbsmax")]
    if not star_mass or not usable:
        return None
    no_mass, no_ecc, members = [], [], []
    for i, r in enumerate(usable):
        mass, ecc = catalog.number(r, "pl_bmassj"), catalog.number(r, "pl_orbeccen")
        if mass is None:
            no_mass.append(r["pl_name"])
        if ecc is None:
            no_ecc.append(r["pl_name"])
        size = catalog.number(r, "pl_rade") or 1.5
        members.append({"name": r["pl_name"], "mass": (mass or 0.0) * 9.5458e-4,
                        "a": catalog.number(r, "pl_orbsmax"), "e": ecc or 0.0,
                        "color": _PLANET_COLORS[i % len(_PLANET_COLORS)],
                        "radius": round(min(12.0, 3 + 1.2 * math.sqrt(size)), 1), "type": "planet"})
    scenario = system_from_elements(
        f"{host} System", f"{len(members)} planet(s) from the NASA Exoplanet Archive",
        {"name": host, "mass": star_mass, "color": "#ff9d5c" if star_mass < 0.6 else "#fff200",
         "radius": 14, "type": "star"}, members)
    notes = scenario["assumptions"]
    if len(usable) < len(rows):
        notes.append(f"{len(rows) - len(usable)} planet(s) without a listed distance are left out")
    if no_ecc:
        notes.append("Circular orbits assumed where no eccentricity is listed: " + ", ".join(no_ecc))
    if no_mass:
        notes.append("Treated as massless because no mass is listed: " + ", ".join(no_mass))
    for kind, text in _MASS_NOTICES.items():
        names = [r["pl_name"] for r in usable if catalog.exoplanet_mass_type(r) == kind]
        if names:
            notes.append(f"{text}: {', '.join(names)}")
    return scenario


KNOWN_SCENARIOS = {
    "solar system": {
        "name": "Solar System",
        "description": "Real solar system from NASA Horizons",
        "use_horizons": ["Sun","Mercury","Venus","Earth","Mars","Jupiter","Saturn","Uranus","Neptune"],
        "integrator": "ias15",
        "t_per_frame": 0.005,
        "scale": 45.0,
    },
    "inner planets": {
        "name": "Inner Planets",
        "description": "Sun + inner 4 planets",
        "use_horizons": ["Sun","Mercury","Venus","Earth","Mars"],
        "integrator": "ias15",
        "t_per_frame": 0.003,
        "scale": 180.0,
    },
}

# ── Per-planet Horizons entries ────────────────────────────────
# Real NASA Horizons positions; matched against the user prompt.
PLANET_HORIZONS = {
    "mercury": {"name": "Mercury Orbit",  "bodies": ["Sun", "Mercury"],
                "scale": 800.0,  "t_per_frame": 0.0005},
    "venus":   {"name": "Venus Orbit",    "bodies": ["Sun", "Venus"],
                "scale": 450.0,  "t_per_frame": 0.001},
    "earth":   {"name": "Earth Orbit",    "bodies": ["Sun", "Earth"],
                "scale": 330.0,  "t_per_frame": 0.0015},
    "mars":    {"name": "Mars Orbit",     "bodies": ["Sun", "Mars"],
                "scale": 230.0,  "t_per_frame": 0.002},
    "jupiter": {"name": "Jupiter Orbit",  "bodies": ["Sun", "Jupiter"],
                "scale": 50.0,   "t_per_frame": 0.01},
    "saturn":  {"name": "Saturn Orbit",   "bodies": ["Sun", "Saturn"],
                "scale": 28.0,   "t_per_frame": 0.02},
    "uranus":  {"name": "Uranus Orbit",   "bodies": ["Sun", "Uranus"],
                "scale": 14.0,   "t_per_frame": 0.05},
    "neptune": {"name": "Neptune Orbit",  "bodies": ["Sun", "Neptune"],
                "scale": 9.0,    "t_per_frame": 0.10},
}


# Bodies with a Hohmann transfer entry (rebound_engine.HOHMANN_PLANETS)
HOHMANN_BODIES = list(PLANET_HORIZONS)

# These mean the user wants something the built-in version does not contain
_EXTRA_BODIES = re.compile(
    r"\b(black ?holes?|neutron|pulsars?|rogue|passing|pass(es)? through|disrupt\w*|"
    r"colli(?:sions?|d\w*)|collaps\w+|merg\w+|without|remov\w+|replac\w+|instead|comets?|asteroids?|"
    r"spacecraft|probe|white dwarfs?|extra|add(ed|ing)?|twice|double(?! (?:star|dwarf|planet|system))|half|"
    r"heavier|lighter)\b")
# Same for scenarios that contain a spacecraft or an asteroid already
_INTRUDERS = re.compile(
    r"\b(black ?holes?|neutron stars?|pulsars?|rogue|passing|pass(es)? through|disrupt\w*|"
    r"colli(?:sions?|d\w*)|white dwarfs?|comets?)\b")
# Bodies with a name but no built-in Lagrange or resonance scenario
_OTHER_WORLDS = re.compile(
    r"\b(pluto|charon|ceres|vesta|eris|io|europa|ganymede|callisto|mimas|enceladus|tethys|dione|rhea|titan|"
    r"iapetus|triton|phobos|deimos|galilean moons?)\b")
_SPECIAL_BINARY = re.compile(
    r"\b(planets?|circumbinary|tatooine|triple|quadruple|hierarchical|centauri|sirius|"
    r"black ?holes?|neutron|pulsars?|white dwarfs?|giants?|spiral\w*|merg\w*|coll\w+)\b")


def _has(text, *words):
    """Whole-word match, allowing a plural s."""
    return any(re.search(rf"\b{re.escape(w)}s?\b", text) for w in words)


def _builtin(scenario, notices=()):
    scenario = copy.deepcopy(scenario)
    return {"ok": True, "scenario": scenario, "source": "builtin",
            "notices": list(scenario.get("assumptions", [])) + list(notices)}


def get_scenario(request: str) -> dict:
    """
    Main entry point. Returns {"ok", "scenario", "source", "notices"} or
    {"ok": False, "error"}.
    """
    req = request.lower().strip()
    if not req:
        return {"ok": False, "error": "Describe what you would like to simulate."}
    try:
        return _match_builtin(req) or _from_language_model(request)
    except ValueError as exc:            # ScenarioError and UnsupportedTransfer among them
        return {"ok": False, "error": describe(exc, "This request could not be turned into a simulation.")}


def _from_language_model(request):
    result = generate_scenario_from_text(request)
    if result["ok"]:
        result["source"] = "ai"
    return result


def _exoplanet_rows(req):
    """Catalogue rows of the exoplanet system named in the request, or []."""
    rows = catalog.find_exoplanet_host(req)
    if not rows:
        planet = catalog.find_exoplanet(req)
        rows = catalog.find_exoplanet_host(planet["hostname"]) if planet else []
    return rows


LAGRANGE_BODIES = ("jupiter", "earth", "neptune")       # and the Moon


def _check_lagrange_bodies(req, planets):
    """Raises ScenarioError if the points of some other body were asked for."""
    unsupported = [p.title() for p in planets if p not in LAGRANGE_BODIES]
    other = _OTHER_WORLDS.search(req)
    if other:
        unsupported.append(other.group(1).title())
    rows = _exoplanet_rows(req)
    if rows:
        unsupported.append(rows[0]["hostname"])
    if re.search(r"\b(binary|binaries|two stars)\b", req):
        unsupported.append("a binary star")
    if _has(req, "moon") and any(p != "earth" for p in planets):
        unsupported.append("moons of other planets")
    if unsupported:
        raise ScenarioError(f"Lagrange points are built in for Jupiter, Earth, Neptune and the Moon, "
                            f"not for {', '.join(unsupported)}. Try \"Earth L2\" or \"Jupiter L4\".")


def _match_builtin(req):
    """Scenarios that need no language model, or None."""
    import rebound_engine as builders
    planets = sorted((p for p in PLANET_HORIZONS if _has(req, p)), key=req.find)

    # Lagrange point / Trojan asteroid. Before Earth-Moon: "earth moon L4".
    m = re.search(r"\bl([1-5])\b", req)
    if m or _has(req, "lagrange", "lagrangian", "trojan"):
        if _INTRUDERS.search(req):
            return None
        _check_lagrange_bodies(req, planets)
        secondary = "Jupiter"
        if _has(req, "moon"):
            secondary = "Moon"
        elif _has(req, "earth", "neptune"):
            secondary = "Earth" if _has(req, "earth") else "Neptune"
        engine = builders.lagrange_point_scenario(f"L{m.group(1)}" if m else "L4", secondary)
        return _builtin(engine.initial_scenario, () if planets or _has(req, "moon") else [
            "No bodies were named, so the Sun and Jupiter are used"])

    # Orbital / mean-motion resonance. A named exoplanet system is built from its own data below.
    if _has(req, "resonance", "resonant") and not _exoplanet_rows(req):
        if _INTRUDERS.search(req):
            return None
        m = re.search(r"(\d+)\s*[:\-/]\s*(\d+)", req)
        notes = ["The period ratio is exact at the start; whether the planets stay locked is not guaranteed"]
        if planets or _OTHER_WORLDS.search(req):
            if not m:
                raise ScenarioError(
                    "The built-in resonance is a generic star with two planets, not the bodies you named. "
                    "Give the ratio to see that, e.g. \"orbital resonance 3:2\" (the ratio of Neptune and Pluto), "
                    "or try \"Galilean moons\" for Io, Europa and Ganymede.")
            notes.append("This is a generic star with two planets in that ratio, not the bodies you named")
        elif not m:
            notes.append("No ratio was given, so 2:1 is shown")
        engine = builders.orbital_resonance_scenario(f"{m.group(1)}:{m.group(2)}" if m else "2:1")
        return _builtin(engine.initial_scenario, notes)

    # Hohmann transfer (defaults to Earth -> Mars, the textbook example)
    moved = physical_transfer(req)
    if moved:
        raise ScenarioError(f"{moved.capitalize()} transfer is not simulated: bodies here are point masses that "
                            "only attract each other. For two stars in orbit, try \"binary star system\".")
    if is_transfer_request(req):
        origin, target, note = transfer_endpoints(req)
        if _INTRUDERS.search(req):
            return None
        return _builtin(builders.hohmann_transfer(origin.title(), target.title()).initial_scenario,
                        [note] if note else [])

    # Anything the systems below do not contain must not be dropped silently
    if _EXTRA_BODIES.search(req):
        return None

    # Moon systems with real data
    if _has(req, "pluto") and _has(req, "charon"):
        return _builtin(moon_system("Pluto"))
    if _has(req, "galilean") or (planets == ["jupiter"] and _has(req, "moon")):
        return _builtin(moon_system("Jupiter"))
    if planets == ["saturn"] and _has(req, "moon", "ring", "titan"):
        return _builtin(moon_system("Saturn"))
    if planets == ["earth"] and _has(req, "moon"):
        if _has(req, "sun"):
            from orbital_physics import sun_earth_moon_system
            return _builtin(sun_earth_moon_system())
        return _builtin(get_earth_moon_scenario())

    # Figure-8 choreography
    if re.search(r"\bfigure[- ]?(8|eight)\b", req):
        return _builtin(builders.three_body_figure8("solar").initial_scenario)

    # Generic binary star. A specific or more complex one is not this.
    if (re.search(r"\bbinary (star|system)s?\b|\btwo (equal[- ]mass )?stars\b|\bstar binary\b", req)
            or req in ("binary", "binaries")) and not _SPECIAL_BINARY.search(req):
        ecc = 0.5 if _has(req, "eccentric", "elliptical") else 0.0
        return _builtin(builders.binary_star_system(eccentricity=ecc).initial_scenario)

    # Known planetary systems by host-star name
    rows = _exoplanet_rows(req)
    if rows:
        scenario = exoplanet_system(rows)
        if scenario:
            return {**_builtin(scenario), "source": "catalog"}

    # Known multi-body scenarios
    for key, val in KNOWN_SCENARIOS.items():
        if re.search(rf"\b{key}\b", req):
            return _builtin(val)

    # Single-planet orbit: real NASA Horizons data. Only when exactly one planet
    # is named and nothing suggests a different system ("hot Jupiter").
    other = r"\b(hot|warm|super|mini|exo\w*|like|sized?|toward|between|to|moons?|rings?|stars?|planets)\b"
    if len(planets) == 1 and not re.search(other, req):
        planet = planets[0]
        ph = PLANET_HORIZONS[planet]
        return _builtin({
            "name":        ph["name"],
            "description": f"Real {planet.title()} orbit — NASA JPL Horizons data",
            "use_horizons": ph["bodies"],
            "integrator":  "ias15",
            "t_per_frame": ph["t_per_frame"],
            "scale":       ph["scale"],
        }, ["Only the Sun and this planet are simulated; the pull of other planets is left out"])
    return None


if __name__ == "__main__":
    for text in ("earth moon", "TRAPPIST-1", "jupiter's galilean moons", "hohmann earth to mars"):
        found = get_scenario(text)
        print(f"{text!r}: {found['scenario']['name']} [{found['source']}]")
        for line in found["notices"]:
            print(f"   note: {line}")
