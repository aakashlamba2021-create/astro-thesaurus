"""
Validates the REBOUND N-body wrapper's energy conservation and orbital
element recovery for scenarios that don't require network access.
"""
import math
import sys
import threading
import time
import types

import pytest

import rebound_engine
from rebound_engine import (
    ReboundEngine,
    binary_star_system,
    hohmann_transfer,
    lagrange_point_scenario,
    orbital_resonance_scenario,
    three_body_figure8,
)

G_SOLAR = 4 * math.pi ** 2


def _circular_two_body_scenario(integrator="ias15"):
    v_circ = math.sqrt(G_SOLAR * 1.0 / 1.0)
    scenario = {
        "name": "Sun-Earth analogue",
        "units": "solar",
        "integrator": integrator,
        "t_per_frame": 0.01,
        "scale": 200,
        "bodies": [
            {"name": "Star", "mass": 1.0, "x": 0, "y": 0, "vx": 0, "vy": 0},
            {"name": "Planet", "mass": 3e-6, "x": 1.0, "y": 0, "vx": 0, "vy": v_circ},
        ],
    }
    engine = ReboundEngine()
    engine.load_scenario(scenario)
    return engine


@pytest.mark.parametrize("integrator", ["ias15", "whfast"])
def test_energy_conserved_over_ten_orbits(integrator):
    engine = _circular_two_body_scenario(integrator)
    engine.sim.integrate(10.0)  # 10 years == 10 orbits for a 1 AU circular orbit
    frame = engine.get_frame()
    # High-quality integrators should hold energy drift near machine precision.
    assert abs(frame["energy_drift"]) < 1e-6


def test_circular_orbit_recovers_correct_semi_major_axis_and_eccentricity():
    engine = _circular_two_body_scenario("ias15")
    elements = engine.get_orbital_elements()
    assert len(elements) == 1
    assert elements[0]["a"] == pytest.approx(1.0, rel=1e-3)
    assert elements[0]["e"] == pytest.approx(0.0, abs=1e-3)


def test_circular_orbit_period_matches_keplers_third_law():
    engine = _circular_two_body_scenario("ias15")
    elements = engine.get_orbital_elements()
    assert elements[0]["P"] == pytest.approx(1.0, rel=1e-3)


def test_reset_restores_initial_energy():
    engine = _circular_two_body_scenario("ias15")
    e0 = engine.sim.energy()
    engine.sim.integrate(5.0)
    engine.reset()
    assert engine.sim.energy() == pytest.approx(e0, rel=1e-9)


def test_figure8_choreography_conserves_energy():
    engine = three_body_figure8()
    engine.sim.integrate(2.0)
    frame = engine.get_frame()
    assert abs(frame["energy_drift"]) < 1e-4


def test_binary_star_system_conserves_total_momentum():
    engine = binary_star_system(mass1=1.0, mass2=0.8, separation=3.0, eccentricity=0.3)
    p1, p2 = engine.sim.particles[0], engine.sim.particles[1]
    total_px = p1.m * p1.vx + p2.m * p2.vx
    total_py = p1.m * p1.vy + p2.m * p2.vy
    assert total_px == pytest.approx(0.0, abs=1e-9)
    assert total_py == pytest.approx(0.0, abs=1e-9)


def test_lagrange_l4_trojan_stays_near_60_degrees_from_secondary():
    # The defining feature of a stable Lagrange point: a test body placed
    # there should co-orbit indefinitely rather than drifting away.
    import math as _math
    engine = lagrange_point_scenario(point="L4", secondary="Jupiter")
    engine.sim.integrate(50.0)  # ~4 Jupiter orbital periods (P=11.86 yr)
    trojan, jup = engine.sim.particles[2], engine.sim.particles[1]
    r_trojan = _math.hypot(trojan.x, trojan.y)
    r_jup = _math.hypot(jup.x, jup.y)
    angle = _math.degrees(_math.acos(
        (trojan.x * jup.x + trojan.y * jup.y) / (r_trojan * r_jup)
    ))
    assert r_trojan == pytest.approx(r_jup, rel=0.02)
    assert angle == pytest.approx(60.0, abs=2.0)


def test_orbital_resonance_produces_exact_period_ratio():
    engine = orbital_resonance_scenario(resonance="3:2")
    elements = engine.get_orbital_elements()
    inner, outer = elements[0], elements[1]
    assert outer["P"] / inner["P"] == pytest.approx(1.5, rel=1e-3)


def test_hohmann_transfer_scenario_has_sun_two_planets_and_spacecraft():
    engine = hohmann_transfer("Earth", "Mars")
    names = [b["name"] for b in engine.body_info]
    assert names == ["Sun", "Earth", "Mars", "Spacecraft"]
    # Spacecraft starts on the departure planet's orbit (r = 1 AU for Earth)
    spacecraft = engine.sim.particles[3]
    assert math.hypot(spacecraft.x, spacecraft.y) == pytest.approx(1.0, rel=1e-3)


# ── Copies of a running simulation ────────────────────────────

HEAD_ON = {"name": "Head-on", "units": "solar", "collisions": True, "t_per_frame": 0.01, "bodies": [
    {"name": "Star", "mass": 1.0, "x": 0, "y": 0, "type": "star", "physical_radius": 0.01},
    {"name": "Falling", "mass": 1e-3, "x": 0.5, "y": 0, "physical_radius": 0.01},
    {"name": "Safe", "mass": 1e-6, "x": 5.0, "y": 0, "vy": 2.8, "physical_radius": 0.001}]}


def _names_after_a_merger(engine):
    for _ in range(12):
        engine.step()
    return [b["name"] for b in engine.get_frame()["bodies"]], engine.collisions, engine.energy_drift()


def test_snapshot_merges_bodies_like_the_original(recwarn):
    engine = ReboundEngine()
    engine.load_scenario(HEAD_ON)
    engine.step()
    copied = engine.snapshot()
    expected = _names_after_a_merger(engine)
    assert expected[0] == ["Star", "Safe"] and expected[1] == 1
    names, collisions, drift = _names_after_a_merger(copied)
    assert (names, collisions) == expected[:2]
    assert drift == pytest.approx(expected[2], abs=1e-9)
    engine.reset()
    assert _names_after_a_merger(engine)[:2] == expected[:2]
    assert not [w for w in recwarn if "function pointers" in str(w.message)]


def test_trajectories_follow_each_body_through_a_merger():
    engine = ReboundEngine()
    engine.load_scenario(HEAD_ON)
    star, falling, safe = engine.get_trajectories(0.2, n_points=40)
    assert len(star) == len(safe) == 40 and 0 < len(falling) < 40
    assert all(x > 4 for x, _ in safe)
    assert engine.sim.N == 3 and engine.sim.t == 0


def test_stepping_a_snapshot_leaves_the_burns_of_the_original():
    engine = hohmann_transfer("Earth", "Mars")
    engine.t_per_frame = engine.initial_scenario["maneuvers"][0]["t"] * 1.01
    copied = engine.snapshot()
    frames = [copied.step(), engine.step()]
    assert all(len(f.get("events", [])) == 1 for f in frames)
    speeds = [next(b["speed"] for b in f["bodies"] if b["name"] == "Spacecraft") for f in frames]
    assert speeds[0] == speeds[1]           # the burn happened in both


# ── Horizons downloads from several threads ───────────────────

class _SlowSimulation:
    """Stands in for rebound.Simulation; each download prints and takes a moment."""
    units = {"length": "au", "time": "yr", "mass": "msun"}
    downloads, running, most = [], 0, 0

    def __init__(self):
        self.particles = []

    def add(self, name=None, date=None, **state):
        cls = _SlowSimulation
        if name:
            cls.running += 1
            cls.most = max(cls.most, cls.running)
            cls.downloads.append(name)
            print("Searching NASA Horizons for", name)
            time.sleep(0.05 * (1 + len(cls.downloads) % 3))
            cls.running -= 1
            state = dict(m=1.0, x=float(len(name)), y=0.0, z=0.0, vx=0.0, vy=0.0, vz=0.0)
        self.particles.append(types.SimpleNamespace(**state))


def test_overlapping_horizons_downloads(monkeypatch):
    monkeypatch.setattr(rebound_engine, "_horizons_cache", {})
    monkeypatch.setattr(_SlowSimulation, "downloads", [])
    before, sims = sys.stdout, [_SlowSimulation() for _ in range(6)]

    def load(sim):
        for name in ("Sun", "Earth"):
            rebound_engine.add_from_horizons(sim, name, 2451545.0)
    threads = [threading.Thread(target=load, args=(s,)) for s in sims]
    for i, t in enumerate(threads):
        t.start()
        time.sleep(0.01)
    for t in threads:
        t.join()
    after, sys.stdout = sys.stdout, before
    assert after is before                          # printing still works
    assert sorted(_SlowSimulation.downloads) == ["Earth", "Sun"] and _SlowSimulation.most == 1
    assert all([p.x for p in s.particles] == [3.0, 5.0] for s in sims)


def test_a_failed_horizons_download_does_not_block_the_next(monkeypatch):
    monkeypatch.setattr(rebound_engine, "_horizons_cache", {})
    sim = _SlowSimulation()
    with monkeypatch.context() as m:
        m.setattr(_SlowSimulation, "add", lambda *a, **k: 1 / 0)
        with pytest.raises(rebound_engine.HorizonsError):
            rebound_engine.add_from_horizons(sim, "Mars", 2451545.0)
    rebound_engine.add_from_horizons(sim, "Mars", 2451545.0)
    assert len(sim.particles) == 1
