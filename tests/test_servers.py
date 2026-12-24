"""HTTP API, WebSocket lifecycle and the static file server. No network or Ollama needed."""
import pathlib
import re
import shutil
import socket
import subprocess
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import api_server
import approx_ephemeris
import config
import ollama_client
import query_rag
import rebound_engine
import simulation_service
import websocket_server
from ollama_client import OllamaError

ROOT = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    def no_model(*_, **__):
        raise OllamaError("unavailable", "Ollama is not running")

    def no_horizons(sim, name, jd):
        raise rebound_engine.HorizonsError("offline")
    monkeypatch.setattr(ollama_client, "generate", no_model)
    monkeypatch.setattr(config, "OLLAMA_BASE", "http://127.0.0.1:9")
    monkeypatch.setattr(config, "CHROMA_PATH", str(tmp_path / "none"))
    monkeypatch.setattr(rebound_engine, "add_from_horizons", no_horizons)
    query_rag.reset_connection()
    yield
    query_rag.reset_connection()


@pytest.fixture
def client():
    with TestClient(websocket_server.app) as c:
        yield c


def until(ws, kind, limit=400):
    """Next message of a type."""
    for _ in range(limit):
        msg = ws.receive_json()
        if msg["type"] == kind:
            return msg
    raise AssertionError(f"no {kind!r} message")


def until_status(ws, text):
    while until(ws, "status")["message"] != text:
        pass


def start(ws, prompt="earth moon", **extra):
    ws.send_json({"action": "start", "prompt": prompt, "fps": 60, **extra})
    return until(ws, "scenario")


# ── REST ──────────────────────────────────────────────────────

def test_page_and_examples(client):
    assert "ASTRO THESAURUS" in client.get("/").text
    assert len(client.get("/api/examples").json()["examples"]) >= 10


def test_the_retired_page_redirects_to_the_current_one(client):
    assert client.get("/index_v2.html", follow_redirects=False).headers["location"] == "/"
    assert client.get("/index_v2.html").text == client.get("/index_rebound.html").text == client.get("/").text


def test_health_works_with_nothing_else_running(client):
    r = client.get("/api/health")
    h = r.json()
    assert r.status_code == 200 and h["status"] == "online"
    assert {"rebound", "model", "rag_docs"} <= set(h)
    assert h["rag_ready"] is False and h["ollama"] is False and h["rag_docs"] == 0
    assert any("rebuild_balanced.py" in m for m in h["messages"])


def test_chat_keeps_its_fields_and_names_its_sources(client):
    r = client.post("/api/chat", json={"message": "What is Mars orbital period?"}).json()
    assert {"text", "plot", "data", "intent", "sim_prompt"} <= set(r)
    assert "686.97" in r["text"] and r["sources"]


def test_simulate_returns_frames(client):
    r = client.post("/api/simulate", json={"prompt": "earth moon", "frames_per_second": 1})
    body = r.json()
    assert r.status_code == 200 and len(body["frames"]) == 5
    assert {"scenario", "source", "elements"} <= set(body)
    assert body["data_source"]["kind"] == "builtin"


@pytest.mark.parametrize("bad", [{"frames_per_second": 0}, {"steps_per_frame": -1},
                                 {"steps_per_frame": 10**9}, {"prompt": "x" * 5000}])
def test_simulate_rejects_unreasonable_input(client, bad):
    assert client.post("/api/simulate", json={"prompt": "earth moon", **bad}).status_code == 422


def test_simulate_explains_when_the_model_is_needed(client):
    r = client.post("/api/simulate", json={"prompt": "five drunk pulsars"})
    assert r.status_code == 400 and "Ollama" in r.json()["error"]


@pytest.mark.parametrize("years", ["-1", "nan", "inf", "1e9", "abc"])
def test_accuracy_rejects_bad_years(client, years):
    assert client.get("/api/accuracy", params={"years": years}).status_code == 422


def test_horizons_outage_is_reported(client):
    r = client.get("/api/horizons")
    assert r.status_code == 500 and r.json()["ok"] is False


def test_cors_allows_local_pages_only(client):
    def allowed(origin):
        return client.get("/api/examples", headers={"Origin": origin}).headers.get(
            "access-control-allow-origin")
    assert allowed("http://localhost:3000") == "http://localhost:3000"
    assert allowed("https://evil.example") is None
    assert allowed("http://localhost.evil.example") is None


def test_api_server_answers_the_same_questions():
    with TestClient(api_server.app) as c:
        r = c.post("/api/chat", json={"message": "What is Mars orbital period?"}).json()
        assert "686.97" in r["text"] and r["plot"]
        assert "mars" in c.get("/api/bodies").json()["bodies"]
        assert c.get("/api/health").json()["status"] == "online"


# ── WEBSOCKET ─────────────────────────────────────────────────

def test_stream_lifecycle(client):
    with client.websocket_connect("/ws/sim") as ws:
        meta = start(ws)["data"]
        assert {"name", "description", "integrator", "N", "scale", "bodies_meta"} <= set(meta)
        assert meta["data_source"]["kind"] == "builtin"
        times = [until(ws, "frame")["data"]["t"] for _ in range(4)]
        assert times[0] == 0 and times == sorted(set(times))

        ws.send_json({"action": "pause"})
        until_status(ws, "Paused")
        ws.send_json({"action": "get_elements"})
        assert ws.receive_json()["type"] == "elements"      # nothing streams while paused
        ws.send_json({"action": "get_accuracy"})
        assert "metrics" in ws.receive_json()["data"]

        ws.send_json({"action": "resume"})
        assert until(ws, "frame")["data"]["t"] > times[-1]
        ws.send_json({"action": "reset"})
        until_status(ws, "Reset")
        ws.send_json({"action": "resume"})
        assert until(ws, "frame")["data"]["t"] < times[-1]
        ws.send_json({"action": "stop"})
        until_status(ws, "Stopped")


@pytest.mark.parametrize("raw", ["not json", "[1, 2]", '{"action": "dance"}',
                                 '{"action": "set_speed", "multiplier": 0}',
                                 '{"action": "set_speed", "multiplier": "fast"}',
                                 '{"action": "start", "prompt": "earth moon", "fps": 0}',
                                 '{"action": "start", "prompt": 7}'])
def test_bad_messages_do_not_end_the_session(client, raw):
    with client.websocket_connect("/ws/sim") as ws:
        ws.send_text(raw)
        assert ws.receive_json()["type"] == "error"
        assert start(ws)["data"]["N"] == 2


@pytest.mark.parametrize("before", [[], ["start", "stop"]])
def test_actions_without_a_simulation_are_answered(client, before):
    with client.websocket_connect("/ws/sim") as ws:
        for action in before:
            ws.send_json({"action": action, "prompt": "earth moon"})
        if before:
            until_status(ws, "Stopped")
        for action in ("resume", "reset", "get_elements", "get_accuracy"):
            ws.send_json({"action": action})
        ws.send_json({"action": "pause"})           # always answered, so a silent server cannot hang the test
        replies = []
        while "Paused" not in replies:
            replies.append(ws.receive_json()["message"])
        assert replies == ["Nothing is running"] * 4 + ["Paused"]
        assert start(ws)["data"]["N"] == 2


def test_failed_request_leaves_the_session_usable(client):
    with client.websocket_connect("/ws/sim") as ws:
        ws.send_json({"action": "start", "prompt": "five drunk pulsars"})
        assert "Ollama" in until(ws, "error")["message"]
        assert start(ws)["data"]["N"] == 2


def test_speed_scales_time_and_survives_reset(client):
    def step(ws):
        first, second = (until(ws, "frame")["data"]["t"] for _ in range(2))
        return second - first
    with client.websocket_connect("/ws/sim") as ws:
        start(ws)
        normal = step(ws)
        ws.send_json({"action": "pause"})
        until_status(ws, "Paused")
        for action in ({"action": "set_speed", "multiplier": 4}, {"action": "reset"}):
            ws.send_json(action)
        until_status(ws, "Reset")
        ws.send_json({"action": "resume"})
        assert step(ws) == pytest.approx(4 * normal, rel=1e-6)


def test_newer_start_replaces_one_still_loading(client, monkeypatch):
    real = simulation_service.prepare

    def slow(prompt, custom_bodies=None):
        if prompt == "slow":
            time.sleep(0.5)
        return real("binary star" if prompt == "slow" else prompt, custom_bodies)
    monkeypatch.setattr(simulation_service, "prepare", slow)
    with client.websocket_connect("/ws/sim") as ws:
        ws.send_json({"action": "start", "prompt": "slow"})
        assert "Earth" in start(ws)["data"]["name"]
        end = time.monotonic() + 0.8
        while time.monotonic() < end:
            assert ws.receive_json()["type"] == "frame"


def test_other_clients_are_served_during_a_slow_start(client, monkeypatch):
    real = simulation_service.prepare

    def slow(prompt, custom_bodies=None):
        time.sleep(1.5)
        return real(prompt, custom_bodies)
    monkeypatch.setattr(simulation_service, "prepare", slow)
    with client.websocket_connect("/ws/sim") as ws:
        ws.send_json({"action": "start", "prompt": "earth moon"})
        until(ws, "status")
        begin = time.monotonic()
        client.get("/api/examples")
        assert time.monotonic() - begin < 1.0


def test_many_slow_starts_cannot_freeze_another_client(client, monkeypatch):
    real, running, peak = simulation_service.prepare, [], []

    def slow(prompt, custom_bodies=None):
        if prompt != "slow":
            return real(prompt, custom_bodies)
        running.append(1)
        peak.append(len(running))
        time.sleep(0.5)
        running.pop()
        return {"ok": False, "error": "slow request finished"}
    monkeypatch.setattr(simulation_service, "prepare", slow)
    with client.websocket_connect("/ws/sim") as watching, client.websocket_connect("/ws/sim") as busy:
        start(watching)
        for _ in range(80):                 # more than there are worker threads
            busy.send_json({"action": "start", "prompt": "slow"})
        longest, last = 0, time.monotonic()
        for _ in range(90):
            assert watching.receive_json()["type"] == "frame"
            longest, last = max(longest, time.monotonic() - last), time.monotonic()
        assert "slow request finished" in until(busy, "error")["message"]     # the newest one is answered
        assert start(busy)["data"]["N"] == 2
    assert longest < 0.4
    assert max(peak) <= websocket_server.MAX_PREPARING


def test_health_answers_while_many_chats_are_slow(client, monkeypatch):
    import chat_service
    from concurrent.futures import ThreadPoolExecutor

    def slow(message):
        time.sleep(1.0)
        return {"text": message}
    monkeypatch.setattr(chat_service, "answer", slow)
    monkeypatch.setattr(ollama_client, "status", lambda: {"running": False, "model_installed": False,
                                                          "message": "off"})
    with ThreadPoolExecutor(45) as pool:
        chats = [pool.submit(client.post, "/api/chat", json={"message": "mars"}) for _ in range(45)]
        time.sleep(0.3)
        begin = time.monotonic()
        assert client.get("/api/health").status_code == 200
        assert time.monotonic() - begin < 0.6
        assert all(c.result().json() == {"text": "mars"} for c in chats)


def test_accuracy_check_does_not_stop_the_stream(client, monkeypatch):
    import orbital_accuracy
    real = orbital_accuracy.compute_accuracy

    def slow(engine):
        time.sleep(0.5)
        return real(engine)
    monkeypatch.setattr(orbital_accuracy, "compute_accuracy", slow)
    with client.websocket_connect("/ws/sim") as ws:
        start(ws)
        ws.send_json({"action": "get_accuracy"})
        kinds = []
        while "accuracy" not in kinds:
            kinds.append(ws.receive_json()["type"])
        assert kinds.count("frame") > 10


@pytest.mark.parametrize("between", ["start", "stop"])
def test_accuracy_of_a_replaced_simulation_is_not_reported(client, monkeypatch, between):
    import threading

    import orbital_accuracy
    release, finished = threading.Event(), threading.Event()

    def check(engine):
        name = engine.meta["name"]
        if name.startswith("Binary"):
            release.wait(10)
            finished.set()
        return {"about": name, "metrics": {}}
    monkeypatch.setattr(orbital_accuracy, "compute_accuracy", check)
    with client.websocket_connect("/ws/sim") as ws:
        ws.send_json({"action": "start", "prompt": "binary star system"})
        until(ws, "frame")
        ws.send_json({"action": "get_accuracy"})
        if between == "stop":
            ws.send_json({"action": "stop"})
            until_status(ws, "Stopped")
        ws.send_json({"action": "start", "prompt": "earth moon"})
        assert until(ws, "scenario")["data"]["name"] == "Earth-Moon System"
        ws.send_json({"action": "get_accuracy"})        # not blocked by the old check either
        reports = [until(ws, "accuracy")["data"]["about"]]
        release.set()
        assert finished.wait(5)
        for _ in range(15):
            msg = ws.receive_json()
            assert msg["type"] in ("frame", "accuracy")
            if msg["type"] == "accuracy":
                reports.append(msg["data"]["about"])
        assert reports == ["Earth-Moon System"]


def test_snapshot_is_independent():
    engine = simulation_service.prepare("earth moon")["engine"]
    copy = engine.snapshot()
    before = copy.get_frame()
    engine.step(50)
    assert copy.get_frame()["bodies"] == before["bodies"]
    assert [b["name"] for b in before["bodies"]] == ["Earth", "Moon"]


def test_custom_bodies_keep_the_users_eccentric_orbit(client):
    bodies = [{"name": "Star", "mass": 1, "x": 0, "y": 0, "type": "star"},
              {"name": "Comet", "mass": 1e-9, "x": 10, "y": 0, "vx": 0, "vy": 0.5}]
    with client.websocket_connect("/ws/sim") as ws:
        data = start(ws, "mine", custom_bodies=bodies)["data"]
        assert data["data_source"]["kind"] == "editor" and data["modifications"] == []
        assert data["orbits"][0]["e"] > 0.9
        comet = until(ws, "frame")["data"]["bodies"][1]
        assert comet["vy"] - 0.5 == pytest.approx(0, abs=1e-6)


@pytest.mark.parametrize("bodies", [["x"], [{"name": "A", "mass": "heavy"}], {"a": 1},
                                    [{"mass": 1, "x": float("nan")}]])
def test_invalid_custom_bodies_are_explained(client, bodies):
    with client.websocket_connect("/ws/sim") as ws:
        ws.send_json({"action": "start", "prompt": "mine", "custom_bodies": bodies})
        assert until(ws, "error")["message"]


def test_other_websites_cannot_open_the_stream(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/sim", headers={"Origin": "https://evil.example"}):
            pass
    with client.websocket_connect("/ws/sim", headers={"Origin": "http://localhost:3000"}) as ws:
        assert start(ws)


LOCAL_HOSTS = ["localhost", "localhost:8000", "LOCALHOST:3000", "127.0.0.1", "127.0.0.1:8123", "[::1]", "[::1]:8000"]
FOREIGN_HOSTS = ["evil.example", "evil.example:8000", "localhost.evil.example", "127.0.0.1.evil.example:8000",
                 "evil.example:80:80", "192.168.1.5:8000", ""]


def _opens(client, host):
    """(HTTP status, whether the stream opens) when the page itself comes from that host."""
    status = client.get("/api/examples", headers={"Host": host}).status_code
    try:
        with client.websocket_connect("/ws/sim", headers={"Host": host, "Origin": f"http://{host}"}) as ws:
            return status, bool(start(ws))
    except WebSocketDisconnect:
        return status, False


@pytest.mark.parametrize("host", LOCAL_HOSTS)
def test_local_host_names_work_on_any_port(client, host):
    assert _opens(client, host) == (200, True)


@pytest.mark.parametrize("host", FOREIGN_HOSTS)
def test_foreign_host_names_are_refused(client, host):
    # DNS rebinding: the page's own domain points at this computer
    assert _opens(client, host) == (400, False)
    with TestClient(api_server.app) as legacy:
        assert legacy.get("/api/bodies", headers={"Host": host}).status_code == 400


def test_a_network_server_answers_to_its_address_and_configured_names(client, monkeypatch):
    monkeypatch.setattr(config, "HOST", "0.0.0.0")
    monkeypatch.setattr(config, "ALLOWED_HOSTS", {"mypc.lan"})
    for host in ("192.168.1.5:8000", "[fe80::1]:8000", "mypc.lan:8000", "localhost:8000"):
        assert _opens(client, host) == (200, True)
    assert _opens(client, "evil.example") == (400, False)


def test_horizons_outage_falls_back_and_says_so(client):
    with client.websocket_connect("/ws/sim") as ws:
        data = start(ws, "solar system")["data"]
    assert data["N"] == 9 and data["data_source"]["kind"] == "approximate"
    assert any("could not be reached" in n for n in data["notices"])


@pytest.mark.parametrize("prompt", ["solar system", "inner planets", "mars orbit"])
def test_the_caption_does_not_claim_horizons_data_after_an_outage(client, prompt):
    with client.websocket_connect("/ws/sim") as ws:
        data = start(ws, prompt)["data"]
    assert data["data_source"]["kind"] == "approximate"
    assert "Horizons" not in data["description"]
    assert "approximate" in data["description"].lower()


def test_the_caption_still_names_horizons_when_its_data_is_used(monkeypatch):
    import simulation_service
    from rebound_engine import ReboundEngine
    from ai_scenario_generator import KNOWN_SCENARIOS

    def loaded(names, integrator="ias15"):
        engine = ReboundEngine()
        engine.load_scenario({"units": "solar", "bodies": [
            {"name": "Sun", "mass": 1.0},
            {"name": "Earth", "mass": 3e-6, "x": 1.0, "vy": 6.283}]})
        engine._epoch_jd = 2461400.5
        return engine

    before = KNOWN_SCENARIOS["solar system"]["description"]
    assert simulation_service.prepare("solar system")["scenario"]["description"] != before   # outage
    monkeypatch.setattr(simulation_service, "load_horizons", loaded)
    result = simulation_service.prepare("solar system")
    assert result["data_source"]["kind"] == "horizons"
    assert result["scenario"]["description"] == before == "Real solar system from NASA Horizons"


@pytest.mark.network
def test_approximate_positions_match_horizons(monkeypatch):
    monkeypatch.undo()
    jd = simulation_service.current_epoch()
    names = simulation_service.SOLAR_SYSTEM_BODIES
    real = {b["name"]: b for b in simulation_service.load_horizons(names).get_frame()["bodies"]}
    for body in approx_ephemeris.approximate_bodies(names[1:], jd):
        ref, sun = real[body["name"]], real["Sun"]
        delta = sum((body[k] - (ref[k] - sun[k])) ** 2 for k in "xyz") ** 0.5
        distance = sum((ref[k] - sun[k]) ** 2 for k in "xyz") ** 0.5
        assert delta / distance < 0.01, body["name"]


# ── STATIC SERVER, SETUP ──────────────────────────────────────

@pytest.fixture(scope="module")
def site(tmp_path_factory):
    """The served files in a folder of their own, next to files that must stay private."""
    parent = tmp_path_factory.mktemp("outside")
    folder = parent / "site"
    folder.mkdir()
    for name in ("server_v2.js", "index_rebound.html", "index_v2.html", "config.py"):
        shutil.copy(ROOT / name, folder)
    (parent / "secret.txt").write_text("private")
    (parent / "secret").mkdir()
    (parent / "secret" / "notes.html").write_text("private")
    yield from _run_static_server(folder)


@pytest.fixture(scope="module")
def static_server():
    yield from _run_static_server(ROOT)


def _run_static_server(folder):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    import os
    proc = subprocess.Popen([node, str(folder / "server_v2.js")], stdout=subprocess.DEVNULL,
                            env={**os.environ, "PORT": str(port), "ASTRO_HOST": "127.0.0.1"})
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            break
        except OSError:
            time.sleep(0.05)
    yield port
    proc.kill()
    proc.wait()


def raw_get(port, path):
    """Sends the path untouched; HTTP libraries would normalise '..'."""
    with socket.create_connection(("127.0.0.1", port), 5) as s:
        s.sendall(f"GET {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
        data = b""
        while chunk := s.recv(65536):
            data += chunk
    return int(re.match(rb"HTTP/1.1 (\d+)", data).group(1))


def test_static_server_serves_the_pages(static_server):
    for path in ("/", "/?x=1", "/index_rebound.html", "/index_v2.html"):
        assert raw_get(static_server, path) == 200
    assert raw_get(static_server, "/archive/index_v2.html") == 404


@pytest.mark.parametrize("path", ["/../README.md", "/%2e%2e/README.md", "/..%5cREADME.md", "/.git/config",
                                  "/config.py", "/server_v2.js", "/chroma_db/chroma.sqlite3", "/toString",
                                  "/__proto__"])
def test_static_server_exposes_nothing_else(static_server, path):
    assert raw_get(static_server, path) == 404


@pytest.mark.parametrize("path", ["/../secret.txt", "/../secret/notes.html", "/./../secret.txt",
                                  "/index_v2.html/../../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt",
                                  "/..%5csecret.txt", "/..\\secret.txt", "/config.py"])
def test_static_server_cannot_be_left(site, path):
    # These files exist, so a server that resolves ".." really delivers them
    assert raw_get(site, path) == 404
    assert raw_get(site, "/") == 200


def test_all_modules_import_without_a_database():
    import importlib
    for name in ("add_concept", "rebuild_balanced", "chat_service", "intent_parser", "visualizer"):
        importlib.import_module(name)
