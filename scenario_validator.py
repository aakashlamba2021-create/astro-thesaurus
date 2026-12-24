"""
Scenario validation: classify, explain and warn. Do not silently rewrite.

Every simulation request ends up here before it reaches REBOUND. Two jobs:

1. normalize_scenario()  makes untrusted input (LLM output, custom bodies) safe
   to load: finite numbers, known integrator, valid colours, sane limits. It
   raises ScenarioError when the input cannot be used.

2. validate_scenario()   works out what each body orbits, classifies the orbit
   and reports anything suspicious. Eccentric, hyperbolic, retrograde, binary
   and chaotic set-ups are all legitimate physics, so they are described, not
   "corrected".

A velocity is replaced only when the caller passes auto_fix=True AND the value
is a recognisable mistake rather than an unusual orbit (see _is_unit_mistake
and _is_missing_velocity) AND the request did not ask for that behaviour. The
original scenario is kept under "original_scenario" and every change is listed
in "modifications".
"""

import copy
import logging
import math
import re

from errors import UserError, shorten
from orbital_physics import (
    COMPARABLE_MASS_RATIO,
    G_REBOUND,
    barycentre,
    circular_orbit_velocity as _circular_orbit_velocity,
    classify_eccentricity,
    escape_velocity as _escape_velocity,
    find_host,
    relative_orbit,
)

log = logging.getLogger(__name__)

INTEGRATORS = ("ias15", "whfast", "mercurius", "leapfrog", "saba", "bs")
MAX_BODIES = 200
SUN_RADIUS_AU = 0.00465047

# Words in a request (or scenario) that mean "this is supposed to look odd".
_INTENT_WORDS = re.compile(
    r"\b(collid\w*|collision\w*|crash\w*|fall\w*|plung\w*|infall\w*|head[- ]?on|impact\w*|"
    r"free[- ]?fall|drop\w*|at rest|stationary|escap\w*|eject\w*|flyby|fly[- ]?by|flying|"
    r"hyperbolic|parabolic|interstellar|rogue|slingshot|gravity assist|eccentric\w*|"
    r"elliptical|comet\w*|chao\w*|unstable|merg\w*|scatter\w*|random|cold collapse)\b", re.I)

_HEX_COLOR = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})\Z")
_NAMED_COLORS = {
    "red": "#ff4444", "orange": "#ff6b35", "yellow": "#fff200", "gold": "#ffd700",
    "green": "#4fffb0", "blue": "#44aaff", "purple": "#bf7fff", "white": "#ffffff",
    "gray": "#b5b5b5", "grey": "#b5b5b5", "brown": "#c88b3a", "pink": "#ff8fc7",
    "cyan": "#7de8e8", "black": "#220022",
}


class ScenarioError(UserError):
    """The scenario cannot be simulated as given; the message says why."""


def circular_orbit_velocity(mass_central, radius):
    """Circular orbital velocity (AU/yr); 0 for non-physical input."""
    if radius <= 0 or mass_central <= 0:
        return 0
    return _circular_orbit_velocity(mass_central, radius)


def escape_velocity(mass_central, radius):
    """Escape velocity (AU/yr); 0 for non-physical input."""
    if radius <= 0 or mass_central <= 0:
        return 0
    return _escape_velocity(mass_central, radius)


# ── 1. MAKE UNTRUSTED INPUT SAFE ──────────────────────────────

def _number(value, default, label, lo=-math.inf, hi=math.inf):
    if value is None:
        return default
    if isinstance(value, bool):
        raise ScenarioError(f"{label} must be a number, got {shorten(value)}")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ScenarioError(f"{label} must be a number, got {shorten(value)}") from None
    if not math.isfinite(number):
        raise ScenarioError(f"{label} must be finite, got {shorten(value)}")
    if not lo <= number <= hi:
        raise ScenarioError(f"{label} = {number:g} is outside the allowed range [{lo:g}, {hi:g}]")
    return number


def _color(value):
    text = str(value or "").strip()
    if _HEX_COLOR.match(text):
        return text
    return _NAMED_COLORS.get(text.lower(), "#ffffff")


def _flag(value, default, label):
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ScenarioError(f"{label} must be true or false, got {shorten(value)}")
    return value


def _maneuvers(raw, names):
    """Engine burns, in order of time: [{"t", "body", "match"}]."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_BODIES:
        raise ScenarioError(f"maneuvers must be a list of at most {MAX_BODIES} engine burns")
    burns = []
    for i, burn in enumerate(raw, 1):
        if not isinstance(burn, dict):
            raise ScenarioError(f"Engine burn {i} must be an object with t, body and match")
        t = _number(burn.get("t"), None, f"Engine burn {i}: t", 0.0, 1e9)
        if t is None:
            raise ScenarioError(f"Engine burn {i} has no time t")
        for key in ("body", "match"):
            if not isinstance(burn.get(key), str) or burn[key] not in names:
                raise ScenarioError(f"Engine burn {i}: {key} must name a body of this system, "
                                    f"got {shorten(burn.get(key))}")
        if burn["body"] == burn["match"]:
            raise ScenarioError(f"Engine burn {i}: a body cannot match its own velocity")
        burns.append({"t": t, "body": burn["body"], "match": burn["match"]})
    return sorted(burns, key=lambda b: b["t"])


def normalize_scenario(scenario: dict) -> dict:
    """
    Return a cleaned copy that is safe to hand to ReboundEngine.load_scenario().

    Physical quantities (mass, position, velocity) are never adjusted, only
    checked. Display fields (colour, radius, scale) fall back to defaults.
    """
    if not isinstance(scenario, dict):
        raise ScenarioError("Scenario must be a JSON object")
    if "use_horizons" in scenario:
        return copy.deepcopy(scenario)

    raw_bodies = scenario.get("bodies")
    if not isinstance(raw_bodies, list) or not raw_bodies:
        raise ScenarioError("Scenario contains no bodies")
    if len(raw_bodies) > MAX_BODIES:
        raise ScenarioError(f"Too many bodies: {len(raw_bodies)} (limit {MAX_BODIES})")

    out = copy.deepcopy(scenario)
    out["name"] = str(scenario.get("name") or "Simulation")[:120]
    out["description"] = str(scenario.get("description") or "")[:400]

    units = str(scenario.get("units") or "solar").lower()
    if units not in ("solar", "normalized"):
        raise ScenarioError(f"Unsupported units {shorten(units)}; use 'solar' (AU, yr, Msun)")
    out["units"] = units

    integrator = str(scenario.get("integrator") or "ias15").lower()
    out["integrator"] = integrator if integrator in INTEGRATORS else "ias15"
    out["t_per_frame"] = _number(scenario.get("t_per_frame"), 0.005, "t_per_frame", 1e-12, 1e4)
    out["scale"] = _number(scenario.get("scale"), 180.0, "scale", 1e-6, 1e12)
    if "dt" in scenario:
        out["dt"] = _number(scenario["dt"], 0.001, "dt", 1e-12, 1e3)
    if "softening" in scenario:
        out["softening"] = _number(scenario["softening"], 0.0, "softening", 0.0, 1e3)

    bodies, used = [], set()
    for i, raw in enumerate(raw_bodies):
        if not isinstance(raw, dict):
            raise ScenarioError(f"Body {i + 1} is not an object")
        body = dict(raw)
        name = str(raw.get("name") or f"Body {i + 1}")[:60]
        unique, n = name, 2
        while unique in used:                 # duplicates would share one trail
            unique, n = f"{name} ({n})", n + 1
        used.add(unique)
        body["name"] = unique
        body["mass"] = _number(raw.get("mass"), 0.0, f"{unique}: mass", 0.0, 1e12)
        for key in ("x", "y", "z", "vx", "vy", "vz"):
            body[key] = _number(raw.get(key), 0.0, f"{unique}: {key}", -1e9, 1e9)
        if "physical_radius" in raw:
            body["physical_radius"] = _number(
                raw["physical_radius"], 0.0, f"{unique}: physical_radius", 0.0, 1e3)
        if "gravity" in raw:
            body["gravity"] = _flag(raw["gravity"], True, f"{unique}: gravity")
        body["color"] = _color(raw.get("color"))
        try:
            body["radius"] = min(40.0, max(1.0, _number(raw.get("radius"), 5.0, "radius")))
        except ScenarioError:
            body["radius"] = 5.0
        body["type"] = str(raw.get("type") or "planet").lower()[:20]
        bodies.append(body)

    if max(b["mass"] for b in bodies) <= 0:
        raise ScenarioError("Every body has zero mass, so there is no gravity to simulate")
    if not any(b["mass"] > 0 and b.get("gravity", True) for b in bodies):
        raise ScenarioError("Gravity is switched off for every body with mass, so there is nothing to simulate")

    for i, a in enumerate(bodies):
        for b in bodies[:i]:
            if (a["x"], a["y"], a["z"]) == (b["x"], b["y"], b["z"]):
                raise ScenarioError(
                    f"{b['name']} and {a['name']} start at exactly the same position; "
                    "gravity between them would be infinite")
    out["bodies"] = bodies
    if "maneuvers" in scenario:
        out["maneuvers"] = _maneuvers(scenario["maneuvers"], used)
    if "collisions" in scenario:
        out["collisions"] = _flag(scenario["collisions"], True, "collisions")
    return out


# ── 2. CLASSIFY AND EXPLAIN ───────────────────────────────────

def _is_missing_velocity(orbit):
    """Practically at rest relative to its host: usually a forgotten velocity."""
    return orbit["speed"] < 0.01 * orbit["v_circular"]


def _is_unit_mistake(orbit):
    """
    More than ten times escape speed. Real flybys are not like this: 'Oumuamua
    passed Earth's distance at about 1.2 times solar escape speed. It is what
    you get when a speed relative to the Sun is used for a moon (e.g. 6.4
    instead of 0.2 AU/yr).
    """
    return orbit["speed"] > 10 * orbit["v_escape"]


def classify_system(bodies):
    """'single', 'two_body', 'binary', 'multiple', 'planetary' or 'hierarchical'."""
    if len(bodies) < 2:
        return "single"
    top = max(b.get("mass", 0) or 0 for b in bodies)
    heavy = [b for b in bodies if (b.get("mass", 0) or 0) > COMPARABLE_MASS_RATIO * top]
    if len(heavy) == 2:
        return "binary"
    if len(heavy) > 2:
        return "multiple"
    if len(bodies) == 2:
        return "two_body"
    root = max(range(len(bodies)), key=lambda i: (bodies[i].get("mass", 0) or 0, -i))
    if any(find_host(bodies, i) not in ([], [root]) for i in range(len(bodies))):
        return "hierarchical"
    return "planetary"


def validate_scenario(scenario: dict, auto_fix: bool = False, request: str = "") -> dict:
    """
    Classify every orbit in a scenario and report anything questionable.

    auto_fix : allow replacing a velocity that is clearly a data-entry mistake.
               Unusual but physical orbits are never touched.
    request  : the user's own words. If they ask for a collision, escape, etc.
               nothing is corrected.

    Returns {"ok", "system_type", "orbits", "issues", "modifications",
             "scenario", "original_scenario", "stats"}
    """
    bodies = scenario.get("bodies") or []
    result = {
        "ok": True, "system_type": classify_system(bodies), "orbits": [], "issues": [],
        "modifications": [], "scenario": scenario, "original_scenario": scenario,
        "stats": {"total_bodies": len(bodies), "issues_found": 0, "issues_fixed": 0},
    }
    if len(bodies) < 2:
        return result

    G = 1.0 if scenario.get("units") == "normalized" else G_REBOUND
    text = " ".join([request, str(scenario.get("name", "")), str(scenario.get("description", ""))])
    odd_on_purpose = bool(_INTENT_WORDS.search(text))
    new_bodies = [dict(b) for b in bodies]

    for i, body in enumerate(bodies):
        host_ids = find_host(bodies, i)
        if not host_ids:
            continue
        name = body.get("name", f"Body-{i}")
        host = barycentre(bodies, host_ids)
        host_name = " + ".join(bodies[j].get("name", f"Body-{j}") for j in host_ids)
        orbit = relative_orbit(host, body, G)
        if orbit is None:
            continue
        kind = classify_eccentricity(orbit["e"])
        if kind == "parabolic" and abs(orbit["speed"] / orbit["v_escape"] - 1) > 1e-3:
            # Moving straight at or away from the host gives e = 1 at any energy
            kind = "hyperbolic" if orbit["speed"] > orbit["v_escape"] else "highly_eccentric"
        # In a compact group of similar masses a two-body orbit is only a snapshot
        chaotic = result["system_type"] == "multiple" and \
            (body.get("mass", 0) or 0) > COMPARABLE_MASS_RATIO * host["mass"]
        info = {
            "body": name, "host": host_name, "type": kind,
            "e": round(orbit["e"], 6),
            "a": None if math.isinf(orbit["a"]) else orbit["a"],
            "periapsis": orbit["periapsis"], "speed": orbit["speed"],
            "v_circular": orbit["v_circular"], "v_escape": orbit["v_escape"],
        }
        if chaotic:
            info["note"] = "Instantaneous two-body value; comparable masses make this orbit change"
        result["orbits"].append(info)

        problem = None
        fixable = False
        if _is_missing_velocity(orbit) and not chaotic:
            problem = (f"{name} is almost at rest relative to {host_name}, so it will fall "
                       f"straight in (a circular orbit here needs {orbit['v_circular']:.4g} AU/yr)")
            fixable = True
        elif _is_unit_mistake(orbit) and not chaotic:
            problem = (f"{name} moves at {orbit['speed']:.4g} AU/yr, "
                       f"{orbit['speed'] / orbit['v_escape']:.0f} times escape speed from "
                       f"{host_name}. That usually means a wrong unit or reference body")
            fixable = True
        elif kind in ("hyperbolic", "parabolic") and not chaotic:
            problem = (f"{name} is not bound to {host_name} (e = {orbit['e']:.3g}): "
                       "it will pass by once and leave")
        elif kind == "highly_eccentric" and not chaotic and \
                "star" in {bodies[j].get("type") for j in host_ids} and \
                orbit["periapsis"] < SUN_RADIUS_AU * max(host["mass"], 0.01) ** 0.8:
            problem = (f"{name} has e = {orbit['e']:.3f} and passes within "
                       f"{orbit['periapsis']:.2g} AU of {host_name}, roughly inside the star")
        if not problem:
            continue

        result["issues"].append(problem)
        if not (auto_fix and fixable) or odd_on_purpose or len(host_ids) > 1:
            continue

        # Give it a circular orbit about its real host, in the host's frame,
        # keeping the sense of rotation it already had.
        rx, ry = body.get("x", 0) - host["x"], body.get("y", 0) - host["y"]
        r2d = math.hypot(rx, ry)
        if r2d <= 0:
            continue
        ux, uy = body.get("vx", 0) - host["vx"], body.get("vy", 0) - host["vy"]
        sense = -1.0 if rx * uy - ry * ux < 0 else 1.0
        fixed = new_bodies[i]
        old = [body.get(k, 0) for k in ("vx", "vy", "vz")]
        fixed["vx"] = host["vx"] - sense * ry / r2d * orbit["v_circular"]
        fixed["vy"] = host["vy"] + sense * rx / r2d * orbit["v_circular"]
        fixed["vz"] = host["vz"]
        result["modifications"].append({
            "body": name, "field": "velocity", "host": host_name, "reason": problem,
            "old": old, "new": [fixed["vx"], fixed["vy"], fixed["vz"]],
            "message": (f"Changed the velocity of {name} from {orbit['speed']:.4g} to "
                        f"{orbit['v_circular']:.4g} AU/yr, a circular orbit around {host_name}"),
        })

    if result["modifications"]:
        result["scenario"] = {**scenario, "bodies": new_bodies}
    result["ok"] = not result["issues"]
    result["stats"]["issues_found"] = len(result["issues"])
    result["stats"]["issues_fixed"] = len(result["modifications"])
    return result


# ── COMPATIBILITY WRAPPERS (names used by older code) ─────────

def validate_and_fix_scenario(scenario: dict, auto_fix: bool = True) -> dict:
    """Same result shape as before, now with classification and no circularising."""
    return validate_scenario(scenario, auto_fix=auto_fix)


def smart_validate_scenario(scenario: dict, verbose: bool = True) -> dict:
    result = validate_scenario(scenario, auto_fix=True)
    if verbose:
        log.info("System type: %s", result["system_type"])
    return result


def fix_scenario_velocities(scenario: dict) -> dict:
    """Validate, log what was found, and return the (rarely changed) scenario."""
    result = validate_scenario(scenario, auto_fix=True)
    for line in result["issues"]:
        log.warning("%s", line)
    for change in result["modifications"]:
        log.warning("%s", change["message"])
    return result["scenario"]


# ── EXAMPLE PROBLEMATIC SCENARIOS ─────────────────────────────

EXAMPLE_BAD_SCENARIOS = {
    "moon_falling": {   # heliocentric-sized speed used for a moon: a real mistake
        "name": "Earth-Moon (BROKEN)",
        "bodies": [
            {"name": "Earth", "mass": 3e-6, "x": 0, "y": 0, "vx": 0, "vy": 0},
            {"name": "Moon", "mass": 3.7e-8, "x": 0.00257, "y": 0, "vx": 0, "vy": 6.396},
        ],
    },
    "planet_crash": {   # physical, but plunges into the star
        "name": "Hot Jupiter (BROKEN)",
        "bodies": [
            {"name": "Star", "mass": 1.0, "x": 0, "y": 0, "vx": 0, "vy": 0, "type": "star"},
            {"name": "Hot Jupiter", "mass": 0.001, "x": 0.05, "y": 0, "vx": 0, "vy": 0.5},
        ],
    },
    "escape": {
        "name": "Runaway Moon (BROKEN)",
        "bodies": [
            {"name": "Planet", "mass": 1e-5, "x": 0, "y": 0, "vx": 0, "vy": 0},
            {"name": "Moon", "mass": 1e-8, "x": 0.01, "y": 0, "vx": 0, "vy": 10.0},
        ],
    },
}


if __name__ == "__main__":
    for key, example in EXAMPLE_BAD_SCENARIOS.items():
        report = validate_scenario(example, auto_fix=True)
        print(f"\n[{key}] system type: {report['system_type']}")
        for orbit_info in report["orbits"]:
            print(f"  {orbit_info['body']} around {orbit_info['host']}: "
                  f"{orbit_info['type']}, e = {orbit_info['e']:.4g}")
        for issue in report["issues"]:
            print(f"  WARNING  {issue}")
        for change in report["modifications"]:
            print(f"  CHANGED  {change['message']}")
