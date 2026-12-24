"""
Orbital Accuracy Checker

"Accuracy" is not one number. A simulation can conserve energy to 15 digits and
still be a poor prediction of the real sky, because the MODEL leaves things
out. Every report therefore carries separate `metrics`, each with a plain
statement of what it does and does not show:

  energy              integration error: did the integrator conserve energy?
  angular_momentum    integration error, independent of energy
  element_stability   how far orbits moved from their t=0 shape. Real mutual
                      perturbations change orbits too, so this is NOT an error.
  reference_elements  difference from J2000 mean elements (solar system only)
  ephemeris_position  distance from NASA JPL Horizons at the simulated date.
                      The only comparison with reality.

`overall`/`grade` are kept for API compatibility; `measures` says what they mean
in each mode. They are None when nothing meaningful can be scored.

Modes:

predictive  : integrates forward from the load epoch, then re-queries Horizons at
              epoch + t and compares XYZ positions. Only for simulations loaded
              via load_from_horizons(), and only once time has advanced.
ephemeris   : compares orbital elements (a, e, P) with the J2000 mean elements in
              REFERENCE, for planets orbiting the Sun and the Moon orbiting Earth.
physics     : compares elements with the t=0 snapshot, plus energy conservation.

Score formula for predictive mode (log-scale, an arbitrary but monotonic scale):
    score = max(0, 100 - 10 * log10(max(error_km, 1)))
    1 km → 100  |  1 000 km → 70  |  100 000 km → 50  |  1 AU → ~18
"""

import math

from errors import describe
from orbital_physics import classify_eccentricity

# ── REFERENCE ORBITAL ELEMENTS ────────────────────────────────
# Units: a in AU, e dimensionless, P in years
REFERENCE = {
    "mercury": {"a": 0.38709893,  "e": 0.20563069, "P": 0.24084670},
    "venus":   {"a": 0.72333199,  "e": 0.00677323, "P": 0.61519726},
    "earth":   {"a": 1.00000011,  "e": 0.01671022, "P": 1.00001740},
    "mars":    {"a": 1.52366231,  "e": 0.09341233, "P": 1.88081578},
    "jupiter": {"a": 5.20336301,  "e": 0.04839266, "P": 11.86198220},
    "saturn":  {"a": 9.53707032,  "e": 0.05415060, "P": 29.44749800},
    "uranus":  {"a": 19.19126393, "e": 0.04716771, "P": 84.01204650},
    "neptune": {"a": 30.06896348, "e": 0.00858587, "P": 164.78850100},
    # Earth-centric elements (relative to Earth as primary)
    "moon":    {"a": 0.002570,    "e": 0.05490,   "P": 0.074802},
}


def _relative_error(simulated: float, reference: float,
                    min_denominator: float = 1e-6) -> float:
    """Absolute relative error, denominator floored to avoid div-by-zero."""
    denom = max(abs(reference), min_denominator)
    return abs(simulated - reference) / denom


def kepler_period(a_au: float, M_primary_msun: float) -> float:
    """
    Kepler's 3rd law in solar units (AU, yr, Msun):
        G = 4π²  →  P = sqrt(a³ / M)
    Works for ANY gravitational system — stars, exoplanets, moons.
    """
    if a_au <= 0 or M_primary_msun <= 0:
        return 0.0
    return math.sqrt(a_au ** 3 / M_primary_msun)


def _grade(score: float) -> str:
    if score >= 95: return "A"
    if score >= 85: return "B"
    if score >= 70: return "C"
    if score >= 50: return "D"
    return "F"


def _metric(value, unit, measures, note):
    return {"value": value, "unit": unit, "measures": measures, "note": note}


def conservation_metrics(engine) -> dict:
    """Integration-quality metrics. They say nothing about agreement with reality."""
    energy = engine.energy_drift()
    momentum = engine.angular_momentum_drift()
    return {
        "energy": _metric(
            energy, "relative", "Numerical integration error",
            "|ΔE/E₀|. Small means the equations were solved well, not that they "
            "describe the real system." if energy is not None else
            "Not meaningful for this system (no reference energy)."),
        "angular_momentum": _metric(
            momentum, "relative", "Numerical integration error",
            "|ΔL/L₀|, an independent check of the integrator." if momentum is not None else
            "Not meaningful: the system has almost no net angular momentum."),
    }


MODEL_LIMITATIONS = [
    "Newtonian point masses only: no general relativity, tides, or body shape",
    "Bodies that are not in the simulation exert no pull (e.g. moons, asteroids)",
]


def physics_correctness(engine) -> dict:
    """
    Physics-based accuracy for ANY scenario — no reference table needed.

    Checks two independent things:

    1. Orbital stability / drift  (80 % weight)
       Compares current semi-major axis (a) and eccentricity (e) for each
       orbiting body against the snapshot recorded when the simulation was
       first loaded (engine._initial_elements, t=0).

       a_drift = |a_now - a₀| / a₀
       e_drift = |e_now - e₀| / max(e₀, 0.01)   ← floor avoids div-by-zero
       Score per body = max(0, 1 - mean(a_drift, e_drift)) × 100

       At t=0 every scenario scores 100 % here. A bad integrator lowers the
       score, but so do real perturbations between bodies, so a low value is
       not proof of an error. Bodies that changed host (captured, ejected)
       are listed under "unmatched" instead of being scored.

    2. Energy conservation  (20 % weight)
       drift = |E_now - E₀| / |E₀|
       Energy score = max(0, 1 - drift × 100) × 100
       A drift of 1 % or more zeroes this component.

    `overall` blends the two and is kept for compatibility only; read
    stability_score, energy_drift and `metrics` separately.

    Returns the same shape as compute_accuracy() plus:
        mode             : "physics"
        stability_score  : orbital-drift average [0–100]
        energy_score     : energy conservation score [0–100]
        energy_drift     : fractional energy drift (raw)
    """
    if engine.sim is None or engine.sim.N < 2:
        return {
            "overall": None, "grade": "N/A", "t_years": 0.0,
            "bodies": [], "unmatched": [], "mode": "physics",
            "note": "Need at least 2 bodies to calculate accuracy.",
        }

    t_years      = round(engine.sim.t, 6)
    elements_now = engine.get_orbital_elements()
    elements_t0  = {el["name"]: el for el in engine._initial_elements
                    if "error" not in el}

    # ── Energy conservation ───────────────────────────────────
    metrics = conservation_metrics(engine)
    e_drift = metrics["energy"]["value"]
    energy_score = None if e_drift is None else max(0.0, 1.0 - e_drift * 100.0) * 100.0

    # ── Orbital drift per body ────────────────────────────────
    body_results = []
    unmatched    = []

    for el in elements_now:
        if "error" in el:
            unmatched.append(el.get("name", "?"))
            continue

        name = el["name"]
        t0   = elements_t0.get(name)
        if t0 is None:
            unmatched.append(name)
            continue

        a_now, a_0 = el["a"], t0["a"]      # negative for hyperbolic orbits
        e_now, e_0 = el["e"], t0["e"]

        if el.get("primary") != t0.get("primary"):
            unmatched.append(f"{name} (now orbits {el.get('primary')}, "
                             f"started around {t0.get('primary')})")
            continue

        a_err       = _relative_error(a_now, a_0)
        e_err       = _relative_error(e_now, e_0, min_denominator=0.01)
        drift_score = max(0.0, 1.0 - (a_err + e_err) / 2.0) * 100.0

        body_results.append({
            "planet":     name,
            "score":      round(drift_score, 2),
            "a_t0":       round(a_0,   6),  "a_now":  round(a_now, 6),
            "a_drift%":   round(a_err * 100, 4),
            "e_t0":       round(e_0,   6),  "e_now":  round(e_now, 6),
            "e_drift%":   round(e_err * 100, 4),
            "orbit_type": classify_eccentricity(e_now),
            "primary":    el.get("primary"),
        })

    if not body_results:
        return {
            "overall": None, "grade": "N/A", "t_years": t_years,
            "bodies": [], "unmatched": unmatched, "mode": "physics",
            "note": "Could not compute orbital elements for any body.",
            "metrics": metrics, "limitations": MODEL_LIMITATIONS,
        }

    stability_avg = sum(b["score"] for b in body_results) / len(body_results)
    overall       = stability_avg if energy_score is None else \
        0.8 * stability_avg + 0.2 * energy_score
    metrics["element_stability"] = _metric(
        round(max(max(b["a_drift%"], b["e_drift%"]) for b in body_results), 4),
        "% (largest change)", "Change of orbital shape since t = 0",
        "Bodies pull on each other, so real orbits change too. This is not an error measure.")

    return {
        "overall":         round(overall, 2),
        "grade":           _grade(overall),
        "t_years":         t_years,
        "bodies":          body_results,
        "unmatched":       unmatched,
        "mode":            "physics",
        "stability_score": round(stability_avg, 2),
        "energy_score":    None if energy_score is None else round(energy_score, 2),
        "energy_drift":    e_drift,
        "measures":        "Internal consistency since t = 0. There is no real-world "
                           "reference for this scenario.",
        "metrics":         metrics,
        "limitations":     MODEL_LIMITATIONS,
    }


def accuracy_for_body(sim_elements: dict, planet_name: str) -> dict | None:
    """
    Compare one body's simulated orbital elements against the reference table.

    Parameters
    ----------
    sim_elements : dict with keys 'a', 'e', 'P'
                   (from ReboundEngine.get_orbital_elements())
    planet_name  : e.g. "Earth", "mars", "JUPITER"

    Returns
    -------
    dict with per-metric errors and an overall accuracy score [0–100 %],
    or None if the body is not in the reference table, or if it is not orbiting
    the body the reference is for (planets: Sun, Moon: Earth), or is unbound.
    """
    key = planet_name.lower().strip()
    ref = REFERENCE.get(key)
    if ref is None or sim_elements.get("P") is None:
        return None
    expected = "earth" if key == "moon" else "sun"
    if sim_elements.get("primary", expected).lower() != expected:
        return None

    a_err = _relative_error(sim_elements["a"], ref["a"])

    # Eccentricity can be near zero for nearly-circular orbits.
    # Use 0.01 as the minimum denominator so tiny absolute errors
    # (e.g. 0.001 vs 0.0) don't inflate the relative error catastrophically.
    e_err = _relative_error(sim_elements["e"], ref["e"], min_denominator=0.01)

    P_err = _relative_error(sim_elements["P"], ref["P"])

    mean_err = (a_err + e_err + P_err) / 3.0
    score    = max(0.0, 1.0 - mean_err) * 100.0

    return {
        "planet":   planet_name,
        "score":    round(score, 2),
        "a_ref":    ref["a"],         "a_sim":  round(sim_elements["a"], 6),
        "a_error%": round(a_err * 100, 4),
        "e_ref":    ref["e"],         "e_sim":  round(sim_elements["e"], 6),
        "e_error%": round(e_err * 100, 4),
        "P_ref":    ref["P"],         "P_sim":  round(sim_elements["P"], 6),
        "P_error%": round(P_err * 100, 4),
    }


def predictive_accuracy(engine) -> dict | None:
    """
    Compare simulated positions with NASA JPL Horizons at the simulated epoch.

    Process:
      1. target epoch = load epoch + sim.t Julian years (exact Julian dates).
      2. Load the same bodies from Horizons at that epoch.
      3. Align both sims to their centre of mass and compare XYZ positions.
      4. Score each body on the log scale described in the module docstring.

    Returns None if the engine was not loaded via load_from_horizons() or no
    time has passed (comparing the starting state with itself proves nothing).
    If the Horizons query fails, `overall` is None and "error" says why.
    """
    if not getattr(engine, '_horizons_bodies', None) or getattr(engine, '_epoch_jd', None) is None:
        return None
    if engine.sim is None or engine.sim.N < 2 or engine.sim.t < 1e-9:
        return None

    import rebound
    from rebound_engine import DAYS_PER_YEAR, add_from_horizons, tdb_to_iso

    AU_TO_KM = 149_597_870.7  # 1 AU in km

    t_years   = engine.sim.t
    target_jd = engine._epoch_jd + t_years * DAYS_PER_YEAR
    target_s  = tdb_to_iso(target_jd)
    metrics   = conservation_metrics(engine)

    # Load ground-truth positions from Horizons at the target epoch
    try:
        ref_sim = rebound.Simulation()
        ref_sim.units = ('AU', 'yr', 'Msun')
        for name in engine._horizons_bodies:
            add_from_horizons(ref_sim, name, target_jd)
        ref_sim.move_to_com()
    except Exception as exc:
        return {
            "overall": None, "grade": "N/A",
            "t_years": round(t_years, 6),
            "bodies": [], "unmatched": [],
            "mode": "predictive",
            "error": describe(exc, "The comparison with NASA JPL Horizons failed."),
            "metrics": metrics, "limitations": MODEL_LIMITATIONS,
        }

    body_results = []
    # Skip index 0 (primary / Sun) — only orbiting bodies are meaningful
    for i in range(1, min(engine.sim.N, ref_sim.N, len(engine._horizons_bodies))):
        sim_p = engine.sim.particles[i]
        ref_p = ref_sim.particles[i]
        name  = engine._horizons_bodies[i]

        dx = sim_p.x - ref_p.x
        dy = sim_p.y - ref_p.y
        dz = sim_p.z - ref_p.z
        error_au = math.sqrt(dx*dx + dy*dy + dz*dz)
        error_km = error_au * AU_TO_KM

        # Log-scale score: 1 km → 100%, 10 km → 90%, 1000 km → 70%,
        # 100 000 km → 50%, 1 AU (150 M km) → ~18%
        # score = max(0, 100 - 10 * log10(error_km))  (floor at 1 km to avoid -inf)
        score = max(0.0, 100.0 - 10.0 * math.log10(max(error_km, 1.0)))

        body_results.append({
            "planet":   name,
            "score":    round(score, 2),
            "error_au": round(error_au, 10),
            "error_km": round(error_km, 1),
        })

    if not body_results:
        return None

    overall = sum(b["score"] for b in body_results) / len(body_results)

    worst = max(body_results, key=lambda b: b["error_km"])
    metrics["ephemeris_position"] = _metric(
        worst["error_km"], f"km (largest, {worst['planet']})",
        "Agreement with NASA JPL Horizons",
        f"Distance from the Horizons position on {target_s} UTC. Includes everything "
        "the simplified model leaves out, not just integration error.")

    return {
        "overall":      round(overall, 2),
        "grade":        _grade(overall),
        "t_years":      round(t_years, 6),
        "bodies":       body_results,
        "unmatched":    [],
        "mode":         "predictive",
        "target_date":  target_s,
        "energy_drift": metrics["energy"]["value"],
        "measures":     "Position error against NASA JPL Horizons on a log scale "
                        "(1 km = 100, each factor of 10 costs 10 points).",
        "metrics":      metrics,
        "limitations":  MODEL_LIMITATIONS + [
            "Horizons names such as 'Earth' refer to the planet-moon system barycentre"],
        "note": f"Positions vs NASA JPL Horizons at {target_s} UTC.",
    }


def compute_accuracy(engine) -> dict:
    """
    Run a full accuracy check on a live ReboundEngine.

    Priority:
      1. predictive  — Horizons position comparison at simulated epoch (best)
      2. ephemeris   — orbital element comparison vs J2000 reference table
      3. physics     — orbital drift + energy conservation (custom scenarios)
    """
    # ── 1. Predictive mode (Horizons-loaded sims only) ────────
    pred = predictive_accuracy(engine)
    if pred is not None:
        return pred

    # ── 2. Ephemeris mode ─────────────────────────────────────
    elements_list = engine.get_orbital_elements()

    matched   = []
    unmatched = []

    for el in elements_list:
        if "error" in el:
            unmatched.append(el.get("name", "?"))
            continue
        result = accuracy_for_body(el, el["name"])
        if result is None:
            unmatched.append(el["name"])
        else:
            matched.append(result)

    t_years = round(engine.sim.t, 6) if engine.sim is not None else 0.0

    if not matched:
        # ── 3. Physics mode ───────────────────────────────────
        report = physics_correctness(engine)
        report["note"] = (
            "No solar system reference applies to these bodies. Compared with the "
            "starting orbits and checked energy conservation instead."
        )
        return report

    overall = sum(b["score"] for b in matched) / len(matched)
    metrics = conservation_metrics(engine)
    metrics["reference_elements"] = _metric(
        round(max(max(b["a_error%"], b["e_error%"], b["P_error%"]) for b in matched), 4),
        "% (largest difference)", "Difference from J2000 mean orbital elements",
        "Instantaneous elements oscillate around the mean ones, and scenarios may use "
        "circular orbits on purpose, so some difference is expected.")

    return {
        "overall":   round(overall, 2),
        "grade":     _grade(overall),
        "t_years":   t_years,
        "bodies":    matched,
        "unmatched": unmatched,
        "mode":      "ephemeris",
        "energy_drift": metrics["energy"]["value"],
        "measures":  "Similarity of orbital elements (a, e, P) to J2000 mean values. "
                     "It does not test where the planets are.",
        "metrics":   metrics,
        "limitations": MODEL_LIMITATIONS,
    }


# ── STANDALONE TEST ───────────────────────────────────────────
if __name__ == "__main__":
    from rebound_engine import ReboundEngine
    import json

    # ── TEST 1: real solar system (ephemeris mode) ────────────
    print("=" * 60)
    print("TEST 1 — Solar system from NASA JPL Horizons (ephemeris mode)")
    print("=" * 60)
    e1 = ReboundEngine()
    e1.load_from_horizons(
        ["Sun", "Mercury", "Venus", "Earth", "Mars", "Jupiter", "Saturn"],
        integrator="whfast"
    )
    r1 = compute_accuracy(e1)
    print(f"  Mode    : {r1['mode']}")
    print(f"  Overall : {r1['overall']}%  Grade {r1['grade']}")
    for b in r1["bodies"]:
        print(f"  {b['planet']:<10}  score={b['score']:6.2f}%  "
              f"a_err={b['a_error%']:7.4f}%  "
              f"e_err={b['e_error%']:7.4f}%  "
              f"P_err={b['P_error%']:7.4f}%")

    print()
    e1.sim.integrate(10.0)
    r1b = compute_accuracy(e1)
    print(f"  After 10 yr integration — Overall : {r1b['overall']}%  Grade {r1b['grade']}")

    # ── TEST 2: Hot Jupiter — no reference planets (physics mode) ──
    print()
    print("=" * 60)
    print("TEST 2 — Hot Jupiter system (physics / drift mode)")
    print("=" * 60)
    import math
    G = 4 * math.pi ** 2
    M_star = 1.0
    a_hj   = 0.05   # AU
    v_circ = math.sqrt(G * M_star / a_hj)

    hot_jupiter = {
        "name": "Hot Jupiter", "units": "solar", "integrator": "ias15",
        "t_per_frame": 0.001, "scale": 600,
        "bodies": [
            {"name": "Star",       "mass": M_star, "x": 0,    "y": 0, "vx": 0,      "vy": 0},
            {"name": "Hot Jupiter","mass": 0.001,  "x": a_hj, "y": 0, "vx": 0, "vy": v_circ},
        ]
    }
    e2 = ReboundEngine()
    e2.load_scenario(hot_jupiter)

    print("  At t=0:")
    r2a = compute_accuracy(e2)
    for b in r2a["bodies"]:
        print(f"    {b['planet']:<14}  score={b['score']:6.2f}%  "
              f"a_drift={b['a_drift%']:7.4f}%  e_drift={b['e_drift%']:7.4f}%  "
              f"orbit={b['orbit_type']}")

    e2.sim.integrate(5.0)   # 5 yr forward
    print("  After 5 yr (ias15 — should be stable):")
    r2b = compute_accuracy(e2)
    print(f"    Mode={r2b['mode']}  Overall={r2b['overall']}%  Grade={r2b['grade']}")
    print(f"    Stability={r2b.get('stability_score')}%  Energy={r2b.get('energy_score')}%  "
          f"E_drift={r2b.get('energy_drift')}")
    for b in r2b["bodies"]:
        print(f"    {b['planet']:<14}  score={b['score']:6.2f}%  "
              f"a_drift={b['a_drift%']:7.4f}%  e_drift={b['e_drift%']:7.4f}%  "
              f"orbit={b['orbit_type']}")

    # ── TEST 3: leapfrog on eccentric orbit ───────────────────
    print()
    print("=" * 60)
    print("TEST 3 — Wrong velocity + leapfrog integrator (shows drift)")
    print("=" * 60)
    bad = {
        "name": "Broken", "units": "solar", "integrator": "leapfrog",
        "dt": 0.01,
        "t_per_frame": 0.001, "scale": 600,
        "bodies": [
            {"name": "Star",   "mass": 1.0,   "x": 0,   "y": 0, "vx": 0, "vy": 0},
            {"name": "Planet", "mass": 0.001, "x": 1.0, "y": 0, "vx": 0, "vy": 0.5},
        ]
    }
    # v=0.5 AU/yr at r=1 AU (v_circ ≈ 6.28) → highly elliptical (e≈0.999)
    # leapfrog accumulates energy error on eccentric orbits
    e3 = ReboundEngine()
    e3.load_scenario(bad)
    print("  At t=0 (orbit_type reveals the unusual setup):")
    r3a = compute_accuracy(e3)
    for b in r3a["bodies"]:
        print(f"    {b['planet']:<14}  score={b['score']:6.2f}%  "
              f"e_now={b['e_now']:.4f}  orbit={b['orbit_type']}")

    e3.sim.integrate(10.0)  # 10 yr — leapfrog drifts on eccentric orbits
    print("  After 10 yr (leapfrog drifts on eccentric orbits):")
    r3b = compute_accuracy(e3)
    print(f"    Mode={r3b['mode']}  Overall={r3b['overall']}%  Grade={r3b['grade']}")
    print(f"    Stability={r3b.get('stability_score')}%  E_drift={r3b.get('energy_drift')}")
    for b in r3b["bodies"]:
        print(f"    {b['planet']:<14}  score={b['score']:6.2f}%  "
              f"a_drift={b['a_drift%']:7.4f}%  e_drift={b['e_drift%']:7.4f}%  "
              f"orbit={b['orbit_type']}")
