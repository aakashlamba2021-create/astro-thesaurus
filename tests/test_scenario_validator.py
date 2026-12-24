"""
The validator must describe unusual orbits, not flatten them into circles.
"""
import math

import pytest

from orbital_physics import G_REBOUND, find_host, sun_earth_moon_system
from scenario_validator import (
    EXAMPLE_BAD_SCENARIOS,
    ScenarioError,
    fix_scenario_velocities,
    normalize_scenario,
    validate_scenario,
)

SUN = {"name": "Sun", "mass": 1.0, "x": 0, "y": 0, "vx": 0, "vy": 0, "type": "star"}


def _speed(r, a):
    return math.sqrt(G_REBOUND * (2 / r - 1 / a))


def _at_apoapsis(a, e, name="Body"):
    r = a * (1 + e)
    return {"name": name, "mass": 1e-12, "x": r, "y": 0, "vx": 0, "vy": _speed(r, a)}


@pytest.mark.parametrize("a,e,kind", [
    (1.0, 0.0, "circular"), (1.5, 0.3, "elliptical"),
    (17.8, 0.967, "highly_eccentric"),         # Halley at aphelion: 18 % of circular speed
])
def test_bound_orbits_are_classified_and_never_changed(a, e, kind):
    scenario = {"bodies": [SUN, _at_apoapsis(a, e)]}
    report = validate_scenario(scenario, auto_fix=True)
    assert report["orbits"][0]["type"] == kind
    assert report["orbits"][0]["e"] == pytest.approx(e, abs=1e-6)
    assert report["modifications"] == []
    assert report["scenario"]["bodies"] == scenario["bodies"]


def test_hyperbolic_flyby_is_reported_but_kept():
    v = 1.4 * math.sqrt(2 * G_REBOUND / 5)
    scenario = {"bodies": [SUN, {"name": "Visitor", "mass": 0, "x": 5, "y": 0, "vx": -v, "vy": 1}]}
    report = validate_scenario(scenario, auto_fix=True)
    assert report["orbits"][0]["type"] == "hyperbolic"
    assert "not bound" in report["issues"][0]
    assert report["modifications"] == []


@pytest.mark.parametrize("e", [0.0, 0.6])
def test_binary_stars_are_recognised_and_untouched(e):
    from rebound_engine import binary_star_system
    scenario = binary_star_system(1.0, 0.8, 3.0, e).initial_scenario
    report = validate_scenario(scenario, auto_fix=True)
    assert report["system_type"] == "binary" and report["ok"]
    assert report["orbits"][0]["e"] == pytest.approx(e, abs=1e-6)


def test_moon_is_judged_relative_to_its_planet():
    report = validate_scenario(sun_earth_moon_system(), auto_fix=True)
    moon = next(o for o in report["orbits"] if o["body"] == "Moon")
    assert moon["host"] == "Earth" and moon["type"] == "circular"
    assert report["system_type"] == "hierarchical" and report["ok"]


def test_off_centre_star_does_not_confuse_the_check():
    # Distance used to be measured from the origin instead of from the star
    v = math.sqrt(G_REBOUND)
    report = validate_scenario({"bodies": [
        dict(SUN, x=10, vy=3), {"name": "P", "mass": 1e-9, "x": 11, "y": 0, "vx": 0, "vy": 3 + v}]},
        auto_fix=True)
    assert report["orbits"][0]["type"] == "circular" and report["ok"]


def test_star_need_not_be_listed_first():
    planet = {"name": "P", "mass": 1e-6, "x": 1, "y": 0, "vx": 0, "vy": 2 * math.pi}
    report = validate_scenario({"bodies": [planet, SUN]})
    assert [o["body"] for o in report["orbits"]] == ["P"]


def test_circumbinary_planet_orbits_the_barycentre():
    v = math.sqrt(2 * G_REBOUND / 0.2) / 2
    bodies = [dict(SUN, name="A", x=0.1, vy=v), dict(SUN, name="B", x=-0.1, vy=-v),
              {"name": "Tatooine", "mass": 1e-6, "x": 2.0, "y": 0, "vx": 0,
               "vy": math.sqrt(2 * G_REBOUND / 2.0)}]
    assert find_host(bodies, 2) == [0, 1]
    report = validate_scenario({"bodies": bodies}, auto_fix=True)
    tatooine = next(o for o in report["orbits"] if o["body"] == "Tatooine")
    assert tatooine["host"] == "A + B" and tatooine["type"] == "circular"


def test_figure8_is_left_alone():
    from rebound_engine import three_body_figure8
    scenario = three_body_figure8("solar").initial_scenario
    report = validate_scenario(scenario, auto_fix=True)
    assert report["system_type"] == "multiple"
    assert report["modifications"] == [] and report["issues"] == []


def test_heliocentric_speed_given_to_a_moon_is_corrected_and_reported():
    scenario = EXAMPLE_BAD_SCENARIOS["moon_falling"]
    report = validate_scenario(scenario, auto_fix=True)
    moon = report["scenario"]["bodies"][1]
    assert math.hypot(moon["vx"], moon["vy"]) == pytest.approx(0.216, abs=0.002)
    assert report["modifications"][0]["old"][1] == 6.396
    assert report["original_scenario"]["bodies"][1]["vy"] == 6.396      # input untouched
    assert scenario["bodies"][1]["vy"] == 6.396


def test_correction_uses_the_moving_planets_frame_and_keeps_direction():
    system = sun_earth_moon_system()
    system["bodies"][2]["vx"], system["bodies"][2]["vy"] = 0.0, -60.0    # retrograde, absurd
    report = validate_scenario(system, auto_fix=True)
    earth, moon = report["scenario"]["bodies"][1:]
    assert moon["vy"] - earth["vy"] == pytest.approx(-0.216, abs=0.002)


def test_without_auto_fix_nothing_changes():
    report = validate_scenario(EXAMPLE_BAD_SCENARIOS["moon_falling"])
    assert report["issues"] and not report["modifications"]


@pytest.mark.parametrize("request_text", ["planet falling into its star", "head-on collision"])
def test_requested_infall_is_not_corrected(request_text):
    scenario = {"bodies": [SUN, {"name": "P", "mass": 1e-6, "x": 1, "y": 0, "vx": 0, "vy": 0}]}
    assert validate_scenario(scenario, auto_fix=True)["modifications"]
    report = validate_scenario(scenario, auto_fix=True, request=request_text)
    assert report["issues"] and not report["modifications"]


def test_compat_wrapper_keeps_an_eccentric_orbit():
    scenario = {"bodies": [SUN, _at_apoapsis(10, 0.9)]}
    assert fix_scenario_velocities(scenario)["bodies"] == scenario["bodies"]


# ── normalize_scenario: untrusted input ───────────────────────

def _with(**fields):
    return {"bodies": [SUN, {"name": "P", "mass": 1e-6, "x": 1, "y": 0, "vx": 0, "vy": 6, **fields}]}


@pytest.mark.parametrize("bad,message", [
    ({"bodies": []}, "no bodies"),
    ({"bodies": "sun"}, "no bodies"),
    ("text", "JSON object"),
    (_with(x="far"), "must be a number"),
    (_with(vx=float("nan")), "finite"),
    (_with(mass=-1), "outside"),
    (_with(x=0), "same position"),
    ({"bodies": [dict(SUN, mass=0)]}, "zero mass"),
    ({"units": "furlongs", "bodies": [SUN]}, "Unsupported units"),
    ({"bodies": [dict(SUN, x=i) for i in range(500)]}, "Too many"),
])
def test_unusable_input_gives_a_clear_error(bad, message):
    with pytest.raises(ScenarioError, match=message):
        normalize_scenario(bad)


def test_display_fields_fall_back_and_physics_is_untouched():
    out = normalize_scenario({**_with(color="yellow", radius="big", vy=1.23456), "integrator": "magic"})
    body = out["bodies"][1]
    assert body["color"] == "#fff200" and body["radius"] == 5.0
    assert body["vy"] == 1.23456 and out["integrator"] == "ias15"


def test_duplicate_names_are_made_unique():
    out = normalize_scenario({"bodies": [SUN, dict(SUN, x=1), dict(SUN, x=2)]})
    assert [b["name"] for b in out["bodies"]] == ["Sun", "Sun (2)", "Sun (3)"]


@pytest.mark.parametrize("speed_factor, kind", [(2.0, "hyperbolic"), (0.5, "highly_eccentric"), (1.0, "parabolic")])
def test_head_on_motion_is_classified_by_energy(speed_factor, kind):
    escape = math.sqrt(2 * G_REBOUND * 1.0 / 10)
    report = validate_scenario({"bodies": [
        {"name": "Star", "mass": 1.0, "x": 0, "y": 0, "vx": 0, "vy": 0, "type": "star"},
        {"name": "Rogue", "mass": 0.0, "x": 10, "y": 0, "vx": -speed_factor * escape, "vy": 0}]})
    assert report["orbits"][0]["type"] == kind
