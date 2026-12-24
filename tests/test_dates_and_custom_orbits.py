"""Positions for a chosen date, custom systems given by orbital elements, chart data. No network needed."""
import math

import pytest

import approx_ephemeris
import rebound_engine
import simulation_service
from ai_scenario_generator import resolve_orbits
from errors import UserError
from orbital_physics import G_REBOUND
from scenario_validator import ScenarioError
from test_servers import client, offline, until, until_status  # noqa: F401  (fixtures)
from time_scales import tdb_to_utc


# ── Dates ─────────────────────────────────────────────────────

@pytest.mark.parametrize("text, shown", [
    ("1969-07-20", "1969-07-20 12:00"), ("1969-07-20T20:17", "1969-07-20 20:17"), ("2024-02-29 00:00", "2024-02-29 00:00"),
    ("1600-01-01", "1600-01-01 12:00"), ("2500-12-31T23:59Z", "2500-12-31 23:59")])
def test_dates_are_read_as_utc(text, shown):
    assert rebound_engine.tdb_to_iso(simulation_service.parse_date(text)) == shown


@pytest.mark.parametrize("text, reason", [
    ("yesterday", "must look like"), (20, "must look like"), (["2020-01-01"], "must look like"), ("20-07-1969", "must look"),
    ("2023-02-29", "not a date"), ("2020-01-01T25:00", "not a date"), ("1599-12-31", "Dates from"), ("2501-01-01", "Dates from"),
    ("٢٠٢٠-٠١-٠١", "must look like")])
def test_bad_dates_are_explained(text, reason):
    with pytest.raises(UserError, match=reason):
        simulation_service.parse_date(text)


@pytest.mark.parametrize("text, date", [
    ("solar system on 20 July 1969", "1969-07-20"), ("Solar system, May 5th, 2000", "2000-05-05"),
    ("planets on 2020-12-21", "2020-12-21"), ("the 1st of Jan 1900", "1900-01-01"), ("solar system", None),
    ("simulate mars for 2 years", None), ("maybe 20 planets 2000", None)])
def test_dates_written_in_a_request(text, date):
    assert simulation_service.date_in_text(text) == date


def test_the_chosen_date_reaches_the_simulation(client):
    with client.websocket_connect("/ws/sim") as ws:
        ws.send_json({"action": "start", "prompt": "solar system", "date": "1986-02-09T06:00", "paused": True})
        data = until(ws, "scenario")["data"]
        assert data["data_source"]["epoch"] == "1986-02-09 06:00 UTC" and data["paused"]
        shown = {b["name"]: b for b in until(ws, "frame")["data"]["bodies"]}
        jd = simulation_service.parse_date("1986-02-09T06:00")
        expected, _ = approx_ephemeris.heliocentric_state("Jupiter", jd)
        assert shown["Jupiter"]["x"] - shown["Sun"]["x"] == pytest.approx(expected[0], abs=1e-6)
        ws.send_json({"action": "get_elements"})            # paused: the very next message is the answer
        assert ws.receive_json()["type"] == "elements"
        ws.send_json({"action": "resume"})
        assert until(ws, "frame")["data"]["t"] > 0


def test_a_date_in_the_prompt_is_not_ignored():
    result = simulation_service.prepare("solar system on 20 July 1969")
    assert result["data_source"]["epoch"] == "1969-07-20 12:00 UTC"


def test_a_bad_date_does_not_end_the_running_simulation(client):
    with client.websocket_connect("/ws/sim") as ws:
        ws.send_json({"action": "start", "prompt": "earth moon"})
        until(ws, "frame")
        ws.send_json({"action": "start", "prompt": "solar system", "date": "2023-02-30"})
        assert "not a date" in until(ws, "error")["message"]
        assert until(ws, "frame")["data"]["N"] == 2


def test_a_date_without_effect_is_mentioned():
    result = simulation_service.prepare("earth moon", None, "2000-01-01")
    assert any("no effect" in n for n in result["notices"])
    assert not any("no effect" in n for n in simulation_service.prepare("earth moon")["notices"])


def test_no_estimate_outside_the_valid_years():
    result = simulation_service.prepare("solar system", None, "1700-01-01")
    assert not result["ok"] and "1800 to 2050" in result["error"]


def test_horizons_endpoint_checks_the_date(client):
    reply = client.get("/api/horizons", params={"date": "1969-13-01"})
    assert reply.status_code == 422 and "not a date" in reply.json()["error"]


# ── Horizons repeats a failed request once ────────────────────

def test_a_brief_horizons_outage_is_survived(monkeypatch):
    monkeypatch.undo()                                      # the real function, with a stand-in download
    monkeypatch.setattr(rebound_engine, "HORIZONS_RETRY_SECONDS", 0)
    monkeypatch.setattr(rebound_engine, "_horizons_cache", {})
    calls = []

    def download(sim, name, jd):
        calls.append(name)
        if len(calls) == 1:
            raise RuntimeError("503")
        sim.add(m=1.0)
    monkeypatch.setattr(rebound_engine, "_download", download)
    rebound_engine.ReboundEngine().load_from_horizons(["Sun"])
    assert calls == ["Sun", "Sun"]


# ── Custom systems from orbital elements ──────────────────────

STAR = {"name": "Star", "mass": 1.0, "type": "star"}


def custom(**orbit):
    return [STAR, {"name": "Planet", "mass": 1e-6, "orbit": {"around": "Star", **orbit}}]


@pytest.mark.parametrize("orbit", [
    dict(a=1.0, e=0.3, inclination_deg=30, node_deg=40, periapsis_deg=50, anomaly_deg=60),
    dict(a=5.2, e=0.05, inclination_deg=120, node_deg=200, periapsis_deg=310, anomaly_deg=181),
    dict(a=0.05, e=0.9, inclination_deg=89, node_deg=1, periapsis_deg=2, anomaly_deg=270)])
def test_the_simulated_orbit_has_the_elements_that_were_entered(orbit):
    result = simulation_service.prepare("Mine", custom(**orbit))
    assert result["ok"], result
    found = result["engine"].get_orbital_elements()[0]
    for mine, theirs in (("a", "a"), ("e", "e"), ("inclination_deg", "inc"), ("node_deg", "Omega"),
                         ("periapsis_deg", "omega"), ("anomaly_deg", "f")):
        difference = found[theirs] - orbit[mine]
        if mine.endswith("_deg"):
            difference = (difference + 180) % 360 - 180
        assert difference == pytest.approx(0, abs=1e-3), mine


def test_orbits_without_directions_are_placed_as_before():
    """The language model gives only a, e and inclination; v2.1 used this formula."""
    a, e, inc = 1.3, 0.2, math.radians(25)
    body = resolve_orbits({"bodies": custom(a=a, e=e, inclination_deg=25)})["bodies"][1]
    angle, r = math.radians(137.508), a * (1 - e)
    v = math.sqrt(G_REBOUND * (1 + 1e-6) / a * (1 + e) / (1 - e))
    expected = dict(x=r * math.cos(angle), y=r * math.sin(angle), z=0.0, vx=-v * math.sin(angle) * math.cos(inc),
                    vy=v * math.cos(angle) * math.cos(inc), vz=v * math.sin(inc))
    assert {k: body[k] for k in expected} == pytest.approx(expected, abs=1e-12)


def test_a_moon_and_a_circumbinary_planet():
    bodies = [{"name": "A", "mass": 1.0, "type": "star"},
              {"name": "B", "mass": 0.8, "type": "star", "orbit": {"around": "A", "a": 0.2, "e": 0.1}},
              {"name": "P", "mass": 1e-3, "orbit": {"around": ["A", "B"], "a": 3.0, "inclination_deg": 10}},
              {"name": "Moon", "mass": 1e-8, "orbit": {"around": "P", "a": 0.01, "inclination_deg": 40}}]
    result = simulation_service.prepare("Tatooine", bodies)
    primaries = {e["name"]: e["primary"] for e in result["engine"].get_orbital_elements()}
    assert primaries == {"B": "A", "P": "A + B", "Moon": "P"}
    assert result["data_source"]["kind"] == "editor"


@pytest.mark.parametrize("bodies, reason", [
    (custom(a=0), "outside the allowed range"), (custom(a=1, e=1.2), "outside the allowed range"), (custom(e=0.1), "no semi-major"),
    (custom(a=1, anomaly_deg="x"), "must be a number"), (custom(a=1, around="Nobody"), "not another body"),
    ([STAR] * 201, "Too many bodies"), ([{**STAR, "orbit": {"a": 1}}], "itself")])
def test_bad_custom_orbits_are_explained(bodies, reason):
    result = simulation_service.prepare("Mine", bodies)
    assert not result["ok"] and reason in result["error"] and "server window" not in result["error"]


# ── Chart data ────────────────────────────────────────────────

def test_frames_carry_chart_data_from_the_start(client):
    with client.websocket_connect("/ws/sim") as ws:
        ws.send_json({"action": "start", "prompt": "hohmann transfer earth to mars", "fps": 60})
        sample = until(ws, "frame")["data"]["sample"]
        assert {e["name"] for e in sample["elements"]} == {"Earth", "Mars", "Spacecraft"}
        assert sample["momentum_drift"] == 0
        frames = [until(ws, "frame")["data"] for _ in range(40)]
        carrying = [f for f in frames if "sample" in f]
        assert 2 <= len(carrying) < len(frames)              # regularly, but not with every frame
        ws.send_json({"action": "reset"})
        until_status(ws, "Reset")


def test_reset_starts_the_chart_data_again(client):
    with client.websocket_connect("/ws/sim") as ws:
        ws.send_json({"action": "start", "prompt": "earth moon", "paused": True})
        until(ws, "frame")
        ws.send_json({"action": "reset"})
        frame = until(ws, "frame")["data"]
        assert frame["t"] == 0 and frame["sample"]["elements"]
