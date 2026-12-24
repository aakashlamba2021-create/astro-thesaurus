"""Retrieval, intent parsing and chat answers. No network, database or Ollama needed."""
import pytest

import add_concept
import chat_service
import config
import intent_parser
import knowledge_base
import ollama_client
import query_rag
from ollama_client import OllamaError


@pytest.fixture
def no_database(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CHROMA_PATH", str(tmp_path / "missing"))
    query_rag.reset_connection()
    yield tmp_path / "missing"
    query_rag.reset_connection()


@pytest.fixture
def model(monkeypatch):
    """Replaces Ollama. Set .reply to a string or an exception; .prompts records calls."""
    class Fake:
        reply = OllamaError("unavailable", "Ollama is not running")
        prompts = []

        def __call__(self, prompt, system=None, **_):
            self.prompts.append(prompt)
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply
    fake = Fake()
    fake.prompts = []
    monkeypatch.setattr(ollama_client, "generate", fake)
    return fake


class FakeCollection:
    """Returns fixed (id, distance) hits built from the curated notes."""
    def __init__(self, hits):
        self.hits = hits

    def query(self, query_texts, n_results, where=None):
        hits = [h for h in self.hits if not where or knowledge_base.BY_ID[h[0]]["type"] == where["type"]]
        docs = [knowledge_base.BY_ID[i] for i, _ in hits[:n_results]]
        return {"ids": [[d["id"] for d in docs]], "documents": [[d["text"] for d in docs]],
                "metadatas": [[{"type": d["type"], "source": "notes"} for d in docs]],
                "distances": [[dist for _, dist in hits[:n_results]]]}

    def count(self):
        return len(self.hits)


# ── DOMAIN CHECK ──────────────────────────────────────────────

@pytest.mark.parametrize("text", ["Explain vis-viva", "What is escape velocity?", "apsidal precession",
                                  "Tell me about TRAPPIST-1", "How do binary stars orbit?", "What are comets?"])
def test_orbital_questions_are_accepted(text):
    assert query_rag.is_orbital_query(text)


@pytest.mark.parametrize("text", ["best pizza topping", "start my car", "a sunny day", "weather today"])
def test_other_questions_are_rejected(text):
    assert not query_rag.is_orbital_query(text)


# ── RETRIEVAL ─────────────────────────────────────────────────

def test_missing_database_falls_back_to_notes_and_is_not_created(no_database):
    found = query_rag.retrieve("What is the Roche limit?")
    assert found["database"] is False and "rebuild_balanced.py" in found["message"]
    assert "Roche" in found["documents"][0]["title"]
    assert not no_database.exists()
    assert query_rag.status()["ready"] is False
    assert query_rag.query_rag("What is Mars orbital period?") is None


def test_exact_dataset_row_comes_first(no_database):
    first = query_rag.retrieve("What is the eccentricity of comet Halley?")["documents"][0]
    assert first["type"] == "comet" and "0.96" in first["text"]
    assert "Small-Body Database" in first["source"]


def test_distant_matches_are_dropped(monkeypatch):
    concepts = [d["id"] for d in knowledge_base.BY_ID.values() if d["type"] == "concept"]
    monkeypatch.setattr(query_rag, "_collection", FakeCollection([(concepts[0], 0.8), (concepts[1], 1.3)]))
    assert [d["id"] for d in query_rag.retrieve("orbit")["documents"]] == [concepts[0]]
    monkeypatch.setattr(query_rag, "_collection", FakeCollection([(concepts[0], 1.6)]))
    assert query_rag.retrieve("orbit")["documents"] == []


def test_curated_ids_are_unique():
    assert len(knowledge_base.BY_ID) == len(knowledge_base.CONCEPTS)


def test_curated_facts():
    by_title = {knowledge_base.title(d["text"]): d["text"] for d in knowledge_base.BY_ID.values()}
    lagrange = next(t for name, t in by_title.items() if name.startswith("Lagrange"))
    assert "L2" in next(line for line in lagrange.splitlines() if "Webb" in line)


@pytest.mark.parametrize("note, facts", [
    ("concept_mars", ["Inclination: 1.85 degrees", "Phobos (orbits in 7.65 hours)", "Deimos (orbits in 30.3 hours)"]),
    ("concept_earth", ["Perihelion: 0.983 AU", "Aphelion: 1.017 AU", "27.32 days"]),
    ("concept_jupiter", ["Inclination: 1.304 degrees", "115 officially recognized as of 2026", "Callisto", "1 million"]),
    ("concept_saturn", ["Speed: 9.67 km/s", "Inclination: 2.486 degrees", "293 confirmed", "282000 km"]),
    ("concept_escape", ["Sun: 617.6 km/s"]),
    ("concept_resonance", ["near 5:2"]), ("concept_threebody", ["Chenciner and Montgomery 2000"]),
    ("concept_tidal", ["dissipate"]), ("concept_perturbation", ["regression of the nodes"]),
    ("concept_gravity_assist", ["New Horizons"]),
])
def test_facts_of_the_original_notes_are_still_there(note, facts):
    text = knowledge_base.BY_ID[note]["text"]
    assert [f for f in facts if f not in text] == []


def test_questions_about_a_moon_find_its_planet(model, no_database):
    for question, note, fact in (("What is the period of Phobos?", "concept_mars", "7.65 hours"),
                                 ("How long does Deimos take?", "concept_mars", "30.3 hours"),
                                 ("Tell me about Callisto", "concept_jupiter", "Galilean")):
        assert query_rag.retrieve(question)["documents"][0]["id"] == note
        assert fact in chat_service.answer(question)["text"]


def test_planet_notes_are_consistent_with_kepler():
    # a, e, perihelion, aphelion, period and mean speed must describe the same orbit
    import math
    import re

    def value(text, name):
        m = re.search(rf"^{name}: ([\d.]+)", text, re.M)
        return float(m[1]) if m else None
    for planet in knowledge_base.PLANETS:
        text = knowledge_base.BY_ID[f"concept_{planet}"]["text"]
        a, e, days = (value(text, n) for n in ("Semi-major axis", "Eccentricity", "Orbital period"))
        assert days == pytest.approx(365.25 * a ** 1.5, rel=2e-3)
        path = 2 * math.pi * a * 149597870.7 * (1 - e**2 / 4 - 3 * e**4 / 64)       # length of the ellipse
        for name, expected in (("Perihelion", a * (1 - e)), ("Aphelion", a * (1 + e)),
                               ("Orbital period in years", days / 365.25),
                               ("Speed", path / (days * 86400))):
            assert value(text, name) in (None, pytest.approx(expected, rel=6e-3)), (planet, name)


# ── INTENT ────────────────────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("Simulate Mars orbit for 2 years", ("simulate", "mars", "orbit", 730)),
    ("Show Earth to Mars transfer orbit", ("plot", "mars", "transfer", None)),
    ("Hohmann transfer from Earth to Neptune", ("query", "neptune", "transfer", None)),
    ("What is a Hohmann transfer?", ("explain", None, "transfer", None)),
])
def test_common_requests_need_no_model(model, text, expected):
    r = intent_parser.parse_intent(text)
    assert (r["intent"], r["body"], r["action"], r["duration_days"]) == expected
    assert not model.prompts


@pytest.mark.parametrize("reply", ["not json", '["a"]', '{"intent": 5, "duration_days": "soon"}',
                                   OllamaError("timeout", "slow")])
def test_bad_model_replies_give_a_valid_unknown_intent(model, reply):
    model.reply = reply
    r = intent_parser.parse_intent("tell me something nice")
    assert r["intent"] == "unknown" and r["duration_days"] is None
    assert set(r) == {"intent", "body", "action", "duration_days", "reference", "plot_type", "is_orbital"}


# ── CHAT ──────────────────────────────────────────────────────

LEGACY_KEYS = {"text", "plot", "data", "intent", "sim_prompt"}


def test_off_topic_never_reaches_the_model(model):
    r = chat_service.answer("best pizza topping")
    assert LEGACY_KEYS <= set(r) and r["answer_type"] == "none" and not model.prompts


def test_nothing_found_is_admitted_not_invented(model, monkeypatch):
    monkeypatch.setattr(query_rag, "_collection", FakeCollection([]))
    r = chat_service.answer("What is a supernova?")
    assert r["answer_type"] == "none" and "won't guess" in r["text"]
    assert not model.prompts


def test_without_ollama_the_source_data_is_shown(model, no_database):
    r = chat_service.answer("What is the Roche limit?")
    assert r["answer_type"] == "database" and "Roche" in r["text"]
    assert any("Ollama is not running" in n for n in r["notes"])
    assert r["sources"][0]["n"] == 1 and r["model"] is None


def test_transfer_values_are_calculated_and_given_to_the_model(model, no_database):
    model.reply = "It takes 11182.2 days [1]."
    r = chat_service.answer("Hohmann transfer from Earth to Neptune")
    assert (r["data"]["from"], r["data"]["to"]) == ("earth", "neptune")
    assert "CALCULATED" in model.prompts[-1] and "11182.2" in model.prompts[-1]
    assert r["answer_type"] == "ai" and r["plot"]
    assert r["sources"][0]["kind"] == "calculated" and r["sources"][0]["cited"]


@pytest.mark.parametrize("text, pair", [
    ("transfer to Mars from Earth", ("earth", "mars")), ("transfer from Mars to Earth", ("mars", "earth")),
    ("transfer to Jupiter", ("earth", "jupiter")), ("transfer from Venus", ("venus", "earth")),
    ("hohmann transfer", ("earth", "mars")),
])
def test_transfer_direction(text, pair):
    assert chat_service._transfer_pair(text)[:2] == pair


def test_invented_citations_and_numbers_are_caught(model, no_database):
    model.reply = "Mars takes 687 days [1] and has mass 6.42e23 kg [9]."
    r = chat_service.answer("What is Mars orbital period?")
    assert "[1]" in r["text"] and "[9]" not in r["text"]
    assert any("6.42e23" in n for n in r["notes"])
    assert not any("687" in n for n in r["notes"])


def test_partial_orbit_is_not_labelled_with_apsides(model, no_database, monkeypatch):
    import matplotlib.axes
    import physics_engine
    import visualizer
    labels = []
    monkeypatch.setattr(matplotlib.axes.Axes, "annotate", lambda self, text, *a, **k: labels.append(text))
    visualizer.plot_orbit(physics_engine.compute_orbit("mars", 100))
    assert labels == []
    visualizer.plot_orbit(physics_engine.compute_orbit("mars", 687))
    assert labels == ["Perihelion", "Aphelion"]


def test_plots_show_the_computed_numbers_unchanged(monkeypatch):
    import numpy as np
    import physics_engine
    import visualizer
    figures = []
    monkeypatch.setattr(visualizer, "fig_to_base64", figures.append)
    orbit = physics_engine.compute_orbit("mars", 687)
    transfer = physics_engine.compute_hohmann("earth", "mars")
    several = physics_engine.compute_multi_orbit(["mercury", "saturn"], 400)
    visualizer.plot_orbit(orbit)
    visualizer.plot_hohmann(transfer)
    visualizer.plot_multi_orbit(several)
    try:
        path, distance, speed = figures[0].axes[:3]
        drawn = path.collections[0]
        segments = np.array(drawn.get_segments())
        assert np.array_equal(segments[:, 0], np.column_stack([orbit["x"], orbit["y"]])[:-1])
        assert np.array_equal(segments[:, 1], np.column_stack([orbit["x"], orbit["y"]])[1:])
        assert np.array_equal(drawn.get_array(), orbit["v"][:-1])
        for panel, key in ((distance, "r"), (speed, "v")):
            assert np.array_equal(panel.lines[0].get_xydata(), np.column_stack([orbit["t"], orbit[key]]))
        lines = [line.get_xydata() for line in figures[1].axes[0].lines]
        assert any(np.array_equal(line, np.column_stack([transfer["transfer_x"], transfer["transfer_y"]])) for line in lines)
        for line, planet in zip(figures[2].axes[0].lines, several):
            assert np.array_equal(line.get_xydata(), np.column_stack([planet["x"], planet["y"]]))
    finally:
        for figure in figures:
            visualizer.plt.close(figure)


# ── OLLAMA CLIENT ─────────────────────────────────────────────

def test_ollama_down_gives_a_clear_error(monkeypatch):
    monkeypatch.setattr(config, "OLLAMA_BASE", "http://127.0.0.1:9")
    with pytest.raises(OllamaError) as err:
        ollama_client.generate("hi")
    assert err.value.kind == "unavailable"
    assert ollama_client.status()["running"] is False


@pytest.mark.parametrize("text, ok", [('```json\n{"a": 1}\n```', True), ('Sure: {"a": 1} done', True),
                                      ("none", False), ('{"a": ', False)])
def test_extract_json(text, ok):
    if ok:
        assert ollama_client.extract_json(text) == {"a": 1}
    else:
        with pytest.raises(ValueError):
            ollama_client.extract_json(text)


def test_the_query_script_fails_without_a_database(tmp_path):
    # The build pipeline relies on the exit code
    import os
    import pathlib
    import subprocess
    import sys
    script = pathlib.Path(query_rag.__file__)
    done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "ASTRO_CHROMA_PATH": str(tmp_path / "none"), "PYTHONUTF8": "1"})
    assert done.returncode == 1 and "has not been built" in done.stdout


# ── SPEED ─────────────────────────────────────────────────────

def test_the_embedding_model_is_loaded_once(tmp_path, monkeypatch):
    import threading

    import chromadb
    import numpy as np
    from chromadb.utils.embedding_functions import onnx_mini_lm_l6_v2 as onnx

    loads, overlap = [], []

    def embed(self, input):
        if "model" not in vars(self):
            loads.append(1)
            overlap.append(threading.active_count())
            self.__dict__["model"] = "loaded"
        return [np.array([float(len(text)), 1.0, 0.0], dtype=np.float32) for text in input]
    monkeypatch.setattr(onnx.ONNXMiniLM_L6_V2, "__call__", embed)
    monkeypatch.setattr(config, "CHROMA_PATH", str(tmp_path))
    # As rebuild_balanced.py does it: with ChromaDB's default embedding
    chromadb.PersistentClient(path=str(tmp_path)).create_collection(config.COLLECTION).add(
        ids=["a", "b"], documents=["orbit", "a much longer text"], metadatas=[{"type": "concept"}] * 2)
    loads.clear()
    threads = [threading.Thread(target=query_rag._search, args=("orbit", 1)) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert query_rag._search("orbit", 1)[0]["id"] == "a"
    assert len(loads) == 1


def _count_connections(monkeypatch, refused=True):
    import requests
    import urllib3
    calls = []

    def post(url, **_):
        calls.append(url)
        if not refused:
            raise requests.exceptions.ConnectionError("Connection aborted.")
        reason = urllib3.exceptions.NewConnectionError(None, "refused")
        raise requests.exceptions.ConnectionError(urllib3.exceptions.MaxRetryError(None, url, reason))
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(config, "OLLAMA_BASE", "http://ollama.test")
    monkeypatch.setattr(ollama_client, "_off_until", {}, raising=False)
    return calls


def _fails_as_unavailable():
    with pytest.raises(OllamaError) as err:
        ollama_client.generate("hi")
    assert err.value.kind == "unavailable" and "not running" in str(err.value)


def test_ollama_being_off_is_remembered_for_a_moment(monkeypatch):
    calls = _count_connections(monkeypatch)
    for _ in range(3):
        _fails_as_unavailable()
    assert len(calls) == 1
    now = ollama_client.time.monotonic()
    monkeypatch.setattr(ollama_client.time, "monotonic", lambda: now + 60)
    _fails_as_unavailable()
    assert len(calls) == 2


def test_a_health_check_notices_that_ollama_is_back(monkeypatch):
    import requests
    calls = _count_connections(monkeypatch)
    _fails_as_unavailable()

    class Tags:
        def json(self):
            return {"models": [{"name": config.MODEL}]}
    monkeypatch.setattr(requests, "get", lambda *a, **k: Tags())
    assert ollama_client.status()["running"]
    _fails_as_unavailable()
    assert len(calls) == 2


def test_a_broken_connection_does_not_count_as_off(monkeypatch):
    calls = _count_connections(monkeypatch, refused=False)
    _fails_as_unavailable()
    _fails_as_unavailable()
    assert len(calls) == 2


# ── NUMBERS AND THEIR UNITS ───────────────────────────────────

MARS = ("Orbital period: 686.97 days\nSemi-major axis: 1.524 AU\nSpeed from 21.97 to 26.50 km/s\n"
        "Transfer time 259 days\nMass: 6.417 × 10^23 kg\nL2 is 1.5 million km from Earth. Index 4321")


@pytest.mark.parametrize("claim", ["687 kg", "259 AU", "1.524 km", "26.5 days", "21.97 km", "1.5 km", "687%",
                                   "6.417 × 10^20 kg", "2 AU/day", "5 AU", "7 days", "686.97 hours", "12.3 days",
                                   "687-km orbit", "1.88 days", "between 687 and 700 kg"])
def test_a_number_with_the_wrong_unit_is_caught(claim):
    assert chat_service.unsupported_numbers(f"It is {claim}.", MARS)


@pytest.mark.parametrize("claim", ["687 days", "686.97 days", "687-day orbit", "1.88 years", "about 2 years", "259 days",
                                   "1.52 AU", "228 million km", "from 21.97 to 26.5 km/s", "21.97 km/s", "26,500 m/s",
                                   "6.417e23 kg", "6.42 x 10^23 kg", "6.42 × 10²³ kg", "1,500,000 km", "4321 days",
                                   "687", "2 burns", "3. The orbit"])
def test_supported_numbers_are_not_flagged(claim):
    assert chat_service.unsupported_numbers(f"It is {claim}.", MARS) == []


def test_answers_without_citations_are_marked(model, no_database):
    def notes(reply):
        model.reply = reply
        return " ".join(chat_service.answer("What is Mars orbital period?")["notes"])
    assert "cites no sources" in notes("Mars takes 687 days.")
    assert "cites no sources" in notes("Mars takes 687 days [99].")
    assert "cites no sources" not in notes("Mars takes 687 days [1].")
    assert "cites no sources" not in notes("I don't have that data.")
    assert "687" in notes("Mars weighs 687 kg [1].")
