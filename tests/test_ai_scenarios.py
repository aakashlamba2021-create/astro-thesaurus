"""Scenarios written by the language model, with the model replaced by fixed replies."""
import json

import pytest

import ai_scenario_generator as gen
import ollama_client
from orbital_physics import G_REBOUND, relative_orbit
from scenario_validator import ScenarioError, normalize_scenario

STAR = {"name": "Star", "mass": 0.3, "type": "star"}


def planet(name="P", **orbit):
    return {"name": name, "mass": 3e-6, "orbit": {"around": "Star", "a": 0.1, **orbit}}


@pytest.fixture
def replies(monkeypatch):
    """List of model replies; prompts are recorded in .prompts."""
    class Replies(list):
        prompts = []

        def __call__(self, prompt, *_, **__):
            self.prompts.append(prompt)
            reply = self.pop(0)
            return reply if isinstance(reply, str) else json.dumps(reply)
    r = Replies()
    r.prompts = []
    monkeypatch.setattr(ollama_client, "generate", r)
    return r


def orbit_of(scenario, name, host):
    bodies = {b["name"]: b for b in scenario["bodies"]}
    return relative_orbit(bodies[host], bodies[name], G_REBOUND)


@pytest.mark.parametrize("a, e, inc", [(0.1, 0.0, 0), (1.0, 0.05, 0), (17.8, 0.967, 162), (5, 0.6, 30)])
def test_requested_orbit_is_what_is_simulated(a, e, inc):
    s = normalize_scenario(gen.resolve_orbits(
        {"bodies": [STAR, planet(a=a, e=e, inclination_deg=inc)]}))
    got = orbit_of(s, "P", "Star")
    assert got["a"] == pytest.approx(a, rel=1e-9) and got["e"] == pytest.approx(e, abs=1e-9)


def test_moon_and_binary_hosts_in_any_order():
    s = gen.resolve_orbits({"bodies": [
        {"name": "Moon", "mass": 1e-9, "orbit": {"around": "P", "a": 0.001}},
        {"name": "P", "mass": 1e-4, "orbit": {"around": ["Star", "B"], "a": 5}},
        STAR, {"name": "B", "mass": 0.3, "orbit": {"around": "Star", "a": 0.2, "e": 0.3}}]})
    assert orbit_of(s, "Moon", "P")["e"] == pytest.approx(0, abs=1e-9)
    assert orbit_of(s, "B", "Star")["e"] == pytest.approx(0.3)
    bodies = {b["name"]: b for b in s["bodies"]}
    centre = {k: (bodies["Star"][k] + bodies["B"][k]) / 2 for k in ("x", "y", "z", "vx", "vy", "vz")}
    around = relative_orbit({**centre, "mass": 0.6}, bodies["P"], G_REBOUND)
    assert around["a"] == pytest.approx(5) and around["e"] == pytest.approx(0, abs=1e-9)


def test_explicit_coordinates_are_left_alone():
    flyby = {"name": "Rogue", "mass": 0.1, "x": 50, "y": 3, "vx": -9, "vy": 0}
    s = gen.resolve_orbits({"bodies": [STAR, planet(), flyby]})
    assert {k: s["bodies"][2][k] for k in flyby} == flyby
    plain = {"bodies": [STAR, flyby]}
    assert gen.resolve_orbits(plain) is plain


@pytest.mark.parametrize("bodies", [
    [STAR, planet(around="Nobody")], [STAR, planet(around="P")], [STAR, planet(e=1.2)],
    [STAR, planet(a=-1)], [STAR, planet(a="far")], [STAR, planet(a=None)], [STAR, {**planet(), "orbit": "round"}],
    [{"name": "A", "mass": 1, "orbit": {"around": "B", "a": 1}}, {"name": "B", "mass": 1, "orbit": {"around": "A", "a": 1}}],
    [{"name": "Star", "mass": 0}, planet()],
])
def test_impossible_orbits_are_refused(bodies):
    with pytest.raises(ScenarioError):
        gen.resolve_orbits({"bodies": bodies})


def test_a_rejected_reply_is_retried_with_the_reason(replies):
    replies += [{"bodies": [STAR, planet(e=1.5)]}, {"name": "Good", "bodies": [STAR, planet(e=0.05)]}]
    r = gen.get_scenario("a strange dwarf with one world")
    assert r["ok"] and r["source"] == "ai" and "1.5" in replies.prompts[1]
    assert "not observational data" in r["notices"][0] and r["orbits"][0]["type"] == "elliptical"


def test_two_bad_replies_give_an_explanation(replies):
    replies += ["I cannot do that", "{}"]
    r = gen.get_scenario("a strange dwarf with one world")
    assert not r["ok"] and "did not produce a usable scenario" in r["error"]


@pytest.mark.parametrize("request_text, expected", [
    ("Earth L2", "Earth L2"), ("sun-jupiter l5", "Jupiter L5"), ("earth moon L4", "Moon L4")])
def test_a_bare_lagrange_label_is_enough(request_text, expected):
    r = gen.get_scenario(request_text)
    assert r["source"] == "builtin" and expected in r["scenario"]["name"]
