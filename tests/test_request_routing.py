"""
The simulation that starts must be the one that was asked for.

Requests used to be matched on a single word, so "transfer from Earth to Pluto"
ran Mars -> Earth. What is not built in now goes to the language model or is
explained; it is never replaced by something else.
"""
import pytest

import chat_service
import intent_parser
import ollama_client
from ai_scenario_generator import get_scenario
from ollama_client import OllamaError


@pytest.fixture(autouse=True)
def model(monkeypatch):
    """No language model; records whether one was asked."""
    calls = []

    def generate(prompt, *_, **__):
        calls.append(prompt)
        raise OllamaError("unavailable", "Ollama is not running")
    monkeypatch.setattr(ollama_client, "generate", generate)
    return calls


# ── One direction for the chat and the simulator ──────────────

@pytest.mark.parametrize("text, origin, target", [
    ("transfer to Mars from Earth", "Earth", "Mars"),
    ("transfer from Mars to Earth", "Mars", "Earth"),
    ("hohmann transfer from Venus", "Venus", "Earth"),
    ("hohmann transfer to Earth", "Mars", "Earth"),
    ("hohmann transfer from Earth", "Earth", "Mars"),
    ("hohmann transfer to Venus", "Earth", "Venus"),
    ("hohmann transfer venus to jupiter", "Venus", "Jupiter"),
    ("Earth-to-Neptune transfer orbit", "Earth", "Neptune"),
    ("go to the planet Mars from Venus with a Hohmann transfer", "Venus", "Mars"),
    ("with Jupiter in view, transfer from Earth to Saturn", "Earth", "Saturn"),
    ("hohmann transfer", "Earth", "Mars"), ("transfer to Mars to study its rocks", "Earth", "Mars"),
])
def test_chat_and_simulator_agree_on_the_direction(text, origin, target):
    name = get_scenario(text)["scenario"]["name"]
    assert name == f"Hohmann: {origin} → {target}"
    data = chat_service._calculate(text, intent_parser.parse_intent_rules(text) or {}, False)["data"]
    assert (data["from"], data["to"]) == (origin.lower(), target.lower())


def test_assumed_and_omitted_planets_are_mentioned():
    assert any("Earth is assumed" in n for n in get_scenario("transfer from Venus")["notices"])
    assert any("Jupiter is left out" in n
               for n in get_scenario("transfer from Earth to Mars, then Jupiter")["notices"])


def test_intent_names_the_real_destination():
    intent = intent_parser.parse_intent_rules("transfer to Mars from Earth")
    assert (intent["reference"], intent["body"]) == ("earth", "mars")


# ── Not built in: explained, and nothing else is run ──────────

@pytest.mark.parametrize("text, reason", [
    ("transfer orbit from Earth to the Moon", "moon"),
    ("transfer from Earth to Pluto", "pluto"),
    ("transfer Pluto Earth", "pluto"),
    ("transfer from Earth to Kepler-22", "kepler-22"),
    ("geostationary transfer orbit", "geostationary"),
    ("transfer from Earth to Earth", "two different planets"),
    ("mass transfer between two stars", "Mass transfer is not simulated"),
    ("heat transfer in a star", "Heat transfer is not simulated"),
    ("mars L4", "Mars"), ("venus L5", "Venus"), ("saturn L2", "Saturn"), ("pluto L4", "Pluto"),
    ("L4 point of Jupiter's moon Io", "Io"), ("TRAPPIST-1 L4", "TRAPPIST-1"),
    ("Neptune Pluto resonance", "3:2"),
    ("Jupiter Saturn resonance", "generic"),
])
def test_unsupported_requests_are_explained(text, reason, model):
    result = get_scenario(text)
    assert result["ok"] is False and "scenario" not in result
    assert reason in result["error"]
    assert not model                    # the model could not do it either


@pytest.mark.parametrize("text", ["transfer from Earth to Pluto", "transfer orbit from Earth to the Moon",
                                  "geostationary transfer orbit"])
def test_chat_does_not_calculate_another_transfer(text):
    answer = chat_service.answer(text)
    assert answer["data"] is None and answer["plot"] is None
    assert any("eight planets" in n for n in answer["notes"])


def test_chat_does_not_take_mass_transfer_for_a_spacecraft():
    answer = chat_service.answer("What is mass transfer between two stars?")
    assert answer["data"] is None and answer["intent"]["action"] != "transfer"


# ── Extra bodies are not dropped ──────────────────────────────

@pytest.mark.parametrize("text", [
    "TRAPPIST-1 with a black hole", "earth moon with a black hole passing", "binary star with a comet passing",
    "jupiter's moons without Europa", "earth, mars and the moon", "lagrange point with a black hole passing",
    "hohmann transfer from Earth to Mars with a rogue planet", "saturn's moons and jupiter",
])
def test_requests_with_extra_bodies_go_to_the_language_model(text, model):
    result = get_scenario(text)
    assert model and result["ok"] is False and "needs the language model" in result["error"]


# ── What worked before still does ─────────────────────────────

@pytest.mark.parametrize("text, name", [
    ("TRAPPIST-1", "TRAPPIST-1 System"), ("TRAPPIST-1 resonance chain", "TRAPPIST-1 System"),
    ("pluto-charon double dwarf planet", "Pluto-Charon System"),
    ("a collection of the Galilean moons", "Jupiter and the Galilean Moons"),
    ("Jupiter's moons", "Jupiter and the Galilean Moons"), ("Saturn with its rings and moons", "Saturn and its Major Moons"),
    ("earth moon", "Earth-Moon System"), ("James Webb spacecraft at Earth L2", "Earth L2 Lagrange Point"),
    ("collinear lagrange point L1", "Jupiter L1 Lagrange Point"), ("neptune trojan asteroids", "Neptune L4 Trojan Point"),
    ("hohmann transfer of a spacecraft from Earth to Mars", "Hohmann: Earth → Mars"),
    ("Neptune Pluto resonance 3:2", "3:2 Orbital Resonance"), ("orbital resonance", "2:1 Orbital Resonance"),
])
def test_supported_requests_still_start_at_once(text, name, model):
    result = get_scenario(text)
    assert result["ok"] and result["scenario"]["name"] == name and not model


def test_generic_scenarios_say_what_was_assumed():
    def notices(text):
        return " ".join(get_scenario(text)["notices"])
    assert "2:1 is shown" in notices("orbital resonance")
    assert "not the bodies you named" in notices("Neptune Pluto resonance 3:2")
    assert "Sun and Jupiter are used" in notices("lagrange point L1")
