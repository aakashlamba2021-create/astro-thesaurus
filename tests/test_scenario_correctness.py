"""
Regression tests for scenarios that loaded fine but simulated the wrong thing.

Each test integrates the scenario and checks the physics the user was promised,
because "it has four bodies with the right names" passed while the Hohmann
spacecraft was NaN from the first step.
"""
import math

import pytest

from ai_scenario_generator import get_scenario
from rebound_engine import (
    FIGURE8_PERIOD,
    HOHMANN_PLANETS,
    ReboundEngine,
    SimulationStalled,
    binary_star_system,
    hohmann_transfer,
    lagrange_point_scenario,
    orbital_resonance_scenario,
    three_body_figure8,
)


def _particle(engine, name):
    return engine.sim.particles[[b["name"] for b in engine.body_info].index(name)]


def _separation(a, b):
    return math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)


# ── Hohmann transfer ──────────────────────────────────────────

@pytest.mark.parametrize("origin,target", [
    ("Earth", "Mars"), ("Mars", "Earth"), ("Venus", "Jupiter"), ("Earth", "Neptune"),
])
def test_hohmann_spacecraft_reaches_the_target_and_matches_its_orbit(origin, target):
    engine = hohmann_transfer(origin, target)
    burns = []
    for _ in range(330):                       # arrival is at frame 300
        burns += engine.step().get("events", [])
    assert engine.sim.N == 4                   # nothing vanished
    assert len(burns) == 1
    assert burns[0]["miss_distance"] < 1e-6 * HOHMANN_PLANETS[target]["a"]
    craft, planet = _particle(engine, "Spacecraft"), _particle(engine, target)
    assert _separation(craft, planet) < 1e-5 * HOHMANN_PLANETS[target]["a"]
    assert engine.energy_drift() < 1e-9        # the burn is not counted as drift


def test_hohmann_burns_match_the_analytic_calculator():
    from physics_engine import compute_hohmann
    engine = hohmann_transfer("Earth", "Mars")
    expected = compute_hohmann("earth", "mars")
    craft, earth = _particle(engine, "Spacecraft"), _particle(engine, "Earth")
    assert abs(craft.vy - earth.vy) == pytest.approx(expected["delta_v1"], abs=2e-4)
    events = [e for _ in range(305) for e in engine.step().get("events", [])]
    assert events[0]["delta_v"] == pytest.approx(expected["delta_v2"], abs=2e-4)
    assert events[0]["t"] * 365.25 == pytest.approx(expected["transfer_days"], abs=0.1)


def test_scenario_constant_matches_rebound():
    import rebound
    from orbital_physics import G_REBOUND
    sim = rebound.Simulation()
    sim.units = ("AU", "yr", "Msun")
    assert G_REBOUND == pytest.approx(sim.G, rel=1e-12)


def test_hohmann_rejects_same_planet():
    with pytest.raises(ValueError):
        hohmann_transfer("Earth", "Earth")


# ── Figure-8 ──────────────────────────────────────────────────

@pytest.mark.parametrize("units,period", [
    ("normalized", FIGURE8_PERIOD), ("solar", FIGURE8_PERIOD / (2 * math.pi)),
])
def test_figure8_returns_to_its_start_after_one_period(units, period):
    engine = three_body_figure8(units)
    start = [(p.x, p.y) for p in engine.sim.particles]
    engine.sim.integrate(period)
    for p, (x, y) in zip(engine.sim.particles, start):
        assert math.hypot(p.x - x, p.y - y) < 1e-3


def test_app_figure8_prompt_uses_the_periodic_orbit():
    scenario = get_scenario("figure-8 three body")["scenario"]
    engine = ReboundEngine()
    engine.load_scenario(scenario)
    a = engine.sim.particles[0]
    x, y = a.x, a.y
    engine.sim.integrate(FIGURE8_PERIOD / (2 * math.pi))
    assert math.hypot(engine.sim.particles[0].x - x, engine.sim.particles[0].y - y) < 1e-3


# ── Binary stars ──────────────────────────────────────────────

@pytest.mark.parametrize("e", [0.0, 0.3, 0.5, 0.9])
def test_binary_has_the_requested_eccentricity_and_stays_bound(e):
    engine = binary_star_system(mass1=1.0, mass2=0.6, separation=2.0, eccentricity=e)
    orbit = engine.get_orbital_elements()[0]
    assert orbit["e"] == pytest.approx(e, abs=1e-8)
    assert orbit["a"] == pytest.approx(2.0, rel=1e-8)
    engine.sim.integrate(20.0)
    assert _separation(*engine.sim.particles) <= 2.0 * (1 + e) * 1.001


def test_binary_rejects_unbound_eccentricity():
    with pytest.raises(ValueError):
        binary_star_system(eccentricity=1.2)


# ── Lagrange points ───────────────────────────────────────────

@pytest.mark.parametrize("point", ["L1", "L2", "L3", "L4", "L5"])
@pytest.mark.parametrize("secondary", ["Jupiter", "Earth", "Moon"])
def test_lagrange_point_corotates_with_the_secondary(point, secondary):
    engine = lagrange_point_scenario(point, secondary)
    primary, sec, probe = engine.sim.particles
    a = _separation(primary, sec)

    def in_rotating_frame():
        ux, uy = (sec.x - primary.x) / a, (sec.y - primary.y) / a
        dx, dy = probe.x - primary.x, probe.y - primary.y
        return dx * ux + dy * uy, dy * ux - dx * uy

    x0, y0 = in_rotating_frame()
    # A tenth of a period: long enough to fail if the point is wrong, short
    # enough that the instability of L1-L3 has not grown yet.
    engine.sim.integrate(engine.t_per_frame * 250)
    x1, y1 = in_rotating_frame()
    assert math.hypot(x1 - x0, y1 - y0) < 1e-3 * a


def test_lagrange_prompt_respects_the_requested_point():
    assert "L1" in get_scenario("lagrange point L1")["scenario"]["name"]
    assert "L2" in get_scenario("sun earth L2 lagrange point")["scenario"]["name"]
    name = get_scenario("earth moon lagrange point L4")["scenario"]["name"]
    assert name == "Moon L4 Trojan Point"


# ── Resonance ─────────────────────────────────────────────────

def test_resonance_given_in_either_order_is_the_same_system():
    elements = orbital_resonance_scenario("2:3").get_orbital_elements()
    assert elements[1]["P"] / elements[0]["P"] == pytest.approx(1.5, rel=1e-6)


@pytest.mark.parametrize("bad", ["3:0", "0:2", "1:1"])
def test_impossible_resonance_is_a_clear_error(bad):
    with pytest.raises(ValueError):
        orbital_resonance_scenario(bad)
    assert get_scenario(f"orbital resonance {bad}")["ok"] is False


# ── Earth-Moon ────────────────────────────────────────────────

def test_earth_moon_has_the_real_eccentricity_and_period():
    engine = ReboundEngine()
    engine.load_scenario(get_scenario("earth moon")["scenario"])
    moon = engine.get_orbital_elements()[0]
    assert moon["e"] == pytest.approx(0.0549, abs=3e-4)
    assert moon["P"] * 365.25 == pytest.approx(27.32, abs=0.1)


# ── Engine behaviour ──────────────────────────────────────────

def _collision_scenario(**extra):
    return {
        "units": "solar", "integrator": "ias15", "t_per_frame": 0.002, "collisions": True,
        "bodies": [
            {"name": "Star", "mass": 1.0, "x": 0, "y": 0, "vx": 0, "vy": 0, "type": "star"},
            {"name": "Doomed", "mass": 1e-3, "x": 0.3, "y": 0, "vx": 0, "vy": 0},
            {"name": "Survivor", "mass": 1e-6, "x": 3.0, "y": 0, "vx": 0, "vy": 3.6},
        ], **extra,
    }


def test_collision_merges_and_names_stay_with_their_bodies():
    engine = ReboundEngine()
    engine.load_scenario(_collision_scenario())
    collided = any([engine.step()["collision"] for _ in range(60)])
    frame = engine.get_frame()
    assert collided and frame["N"] == 2
    survivor = next(b for b in frame["bodies"] if b["name"] == "Survivor")
    assert survivor["mass"] == pytest.approx(1e-6)
    assert math.hypot(survivor["x"], survivor["y"]) > 2
    # Energy lost in the merger is physics, not integration error
    assert frame["energy_drift"] < 1e-6


def test_reset_brings_back_merged_bodies():
    engine = ReboundEngine()
    engine.load_scenario(_collision_scenario())
    for _ in range(60):
        engine.step()
    assert engine.sim.N == 2
    engine.reset()
    assert [b["name"] for b in engine.get_frame()["bodies"]] == ["Star", "Doomed", "Survivor"]
    assert any([engine.step()["collision"] for _ in range(60)])     # still detects collisions


def test_reset_keeps_the_playback_speed_and_replays_burns():
    engine = hohmann_transfer()
    engine.t_per_frame *= 4
    speed = engine.t_per_frame
    for _ in range(90):
        engine.step()
    engine.reset()
    assert engine.t_per_frame == speed and engine.sim.t == 0
    assert sum(len(engine.step().get("events", [])) for _ in range(90)) == 1


def test_reset_works_for_a_simulation_without_a_body_list():
    # What load_from_horizons() leaves behind; used to raise KeyError('bodies')
    engine = hohmann_transfer()
    engine.initial_scenario = {"use_horizons": ["Sun", "Earth"], "integrator": "ias15"}
    engine.step(5)
    engine.reset()
    assert engine.sim.t == 0


def test_inclined_orbit_keeps_its_third_dimension():
    v, inc = 2 * math.pi, math.radians(30)
    engine = ReboundEngine()
    engine.load_scenario({"units": "solar", "bodies": [
        {"name": "Star", "mass": 1.0},
        {"name": "Tilted", "mass": 0, "x": 1.0, "vy": v * math.cos(inc), "vz": v * math.sin(inc)},
    ]})
    assert engine.get_orbital_elements()[0]["inc"] == pytest.approx(30, abs=1e-3)
    engine.sim.integrate(0.25)
    tilted = next(b for b in engine.get_frame()["bodies"] if b["name"] == "Tilted")
    assert tilted["z"] == pytest.approx(0.5, abs=1e-3)


def test_moon_elements_are_relative_to_earth_not_the_sun():
    from orbital_physics import sun_earth_moon_system
    engine = ReboundEngine()
    engine.load_scenario(sun_earth_moon_system())
    moon = next(e for e in engine.get_orbital_elements() if e["name"] == "Moon")
    assert moon["primary"] == "Earth"
    assert moon["a"] == pytest.approx(0.00257, rel=0.05)


def test_unbound_orbit_has_no_period():
    engine = ReboundEngine()
    engine.load_scenario({"units": "solar", "bodies": [
        {"name": "Sun", "mass": 1.0}, {"name": "Visitor", "mass": 0, "x": 1.0, "vy": 12.0}]})
    visitor = engine.get_orbital_elements()[0]
    assert visitor["e"] > 1 and visitor["a"] < 0 and visitor["P"] is None


def test_stalled_integration_raises_instead_of_hanging(monkeypatch):
    engine = binary_star_system()
    monkeypatch.setattr("rebound_engine.MAX_STEP_SECONDS", 0.0)
    with pytest.raises(SimulationStalled):
        engine._integrate_to(1000.0, budget=0.0)


@pytest.mark.network
def test_horizons_load_reset_and_position_accuracy():
    # The load epoch used to be rounded to midnight, which put every planet up
    # to a day of motion (millions of km) away from its true position.
    from orbital_accuracy import compute_accuracy
    engine = ReboundEngine()
    engine.load_from_horizons(["Sun", "Mercury", "Venus", "Earth", "Mars",
                               "Jupiter", "Saturn", "Uranus", "Neptune"])
    engine.sim.integrate(0.1)
    report = compute_accuracy(engine)
    assert report["mode"] == "predictive"
    assert max(b["error_km"] for b in report["bodies"]) < 20_000
    engine.reset()
    assert engine.sim.t == 0 and engine.sim.N == 9
