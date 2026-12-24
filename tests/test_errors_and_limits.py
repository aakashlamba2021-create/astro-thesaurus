"""Input checks (P5-12), message limits (P5-14) and wording of errors. No network or Ollama needed."""
import asyncio
import json
import math

import pytest
from fastapi.testclient import TestClient

import chat_service
import errors
import orbital_accuracy
import rebound_engine
import scenario_validator
import simulation_service
import websocket_server
from scenario_validator import ScenarioError, normalize_scenario
from test_servers import client, offline, until, until_status  # noqa: F401  (fixtures)

INTERNAL = "unsupported operand type(s) for +: 'int' and 'NoneType'"
STAR = {"name": "Star", "mass": 1.0, "type": "star"}
PLANET = {"name": "Planet", "mass": 1e-6, "x": 1.0, "vy": 6.28}


def scenario(**extra):
    return {"units": "solar", "bodies": [dict(STAR), dict(PLANET)], **extra}


# ── Input checks ──────────────────────────────────────────────

@pytest.mark.parametrize("value", ["no", 0, 1.5, [], {}])
def test_gravity_must_be_true_or_false(client, value):
    with client.websocket_connect("/ws/sim") as ws:
        ws.send_json({"action": "start", "prompt": "mine", "custom_bodies": [STAR, {**PLANET, "gravity": value}]})
        message = until(ws, "error")["message"]
        assert "Planet: gravity must be true or false" in message
        ws.send_json({"action": "start", "prompt": "mine", "custom_bodies": [STAR, {**PLANET, "gravity": False}]})
        assert until(ws, "scenario")["data"]["N"] == 2


@pytest.mark.parametrize("burns, reason", [
    ("soon", "must be a list"), ([3], "must be an object"), ([{}], "has no time"),
    ([{"t": "x", "body": "Planet", "match": "Star"}], "must be a number"),
    ([{"t": -1, "body": "Planet", "match": "Star"}], "outside the allowed range"),
    ([{"t": 1, "body": "Nobody", "match": "Star"}], "must name a body"),
    ([{"t": 1, "body": ["Planet"], "match": "Star"}], "must name a body"),
    ([{"t": 1, "body": "Star", "match": "Star"}], "its own velocity")])
def test_bad_engine_burns_are_explained(burns, reason):
    with pytest.raises(ScenarioError, match=reason):
        normalize_scenario(scenario(maneuvers=burns))


def test_engine_burns_are_sorted_and_run():
    clean = normalize_scenario(scenario(integrator="ias15", t_per_frame=0.1, collisions=False, maneuvers=[
        {"t": 0.3, "body": "Planet", "match": "Star"}, {"t": 0.1, "body": "Planet", "match": "Star"}]))
    assert [b["t"] for b in clean["maneuvers"]] == [0.1, 0.3]
    engine = rebound_engine.ReboundEngine()
    engine.load_scenario(clean)
    assert engine.step()["events"][0]["type"] == "burn"


def test_gravity_cannot_be_off_everywhere():
    with pytest.raises(ScenarioError, match="nothing to simulate"):
        normalize_scenario({"bodies": [{**STAR, "gravity": False}, {**PLANET, "gravity": False}]})


@pytest.mark.parametrize("value", ["x" * 100_000, [1] * 50_000, 10 ** 400, float("inf"), "1e999"],
                         ids=["text", "list", "integer", "infinite", "overflow"])      # short, for Windows
def test_a_bad_value_is_not_repeated_at_length(value):
    with pytest.raises(ScenarioError) as caught:
        normalize_scenario({"bodies": [{**STAR, "mass": value}]})
    assert len(str(caught.value)) < 150


def test_the_built_in_scenarios_pass_the_checks():
    for engine in (rebound_engine.lagrange_point_scenario(), rebound_engine.binary_star_system()):
        assert normalize_scenario(engine.initial_scenario)["bodies"]
    transfer = rebound_engine.hohmann_transfer().initial_scenario
    names = {b["name"] for b in transfer["bodies"]}
    assert scenario_validator._maneuvers(transfer["maneuvers"], names) == transfer["maneuvers"]


# ── Message queue ─────────────────────────────────────────────

class FloodingSocket:
    """Always has another message ready; counts how many were taken from the network."""

    def __init__(self, total):
        self.total, self.taken, self.sent = total, 0, []

    async def receive_text(self):
        await asyncio.sleep(0)
        if self.taken >= self.total:
            raise RuntimeError("closed")
        self.taken += 1
        return json.dumps({"action": "pause"})

    async def send_text(self, text):
        self.sent.append(text)


def test_a_flood_of_messages_waits_outside():
    async def flood():
        socket = FloodingSocket(5000)
        session = websocket_server.SimulationSession(socket)
        reader = asyncio.create_task(session._read())       # nobody handles the messages
        for _ in range(2000):
            await asyncio.sleep(0)
        waiting = socket.taken
        session.inbox.put_nowait(("accuracy", 0, {}))        # results still get through
        assert session.inbox.qsize() == waiting + 1
        reader.cancel()
        return waiting
    assert asyncio.run(flood()) == websocket_server.MAX_QUEUED_MESSAGES


def test_every_message_of_a_flood_is_answered_in_the_end():
    async def flood():
        socket = FloodingSocket(500)
        await asyncio.wait_for(websocket_server.SimulationSession(socket).run(), 30)
        return socket.sent
    assert len(asyncio.run(flood())) == 500


def test_an_oversized_message_is_refused_by_the_real_server():
    import threading
    import time

    import uvicorn
    from websockets.exceptions import ConnectionClosed
    from websockets.sync.client import connect
    options = {}
    original, uvicorn.run = uvicorn.run, lambda app, **kw: options.update(kw)
    try:                                    # the options websocket_server.py really starts with
        import runpy
        runpy.run_path(websocket_server.__file__, run_name="__main__")
    finally:
        uvicorn.run = original
    server = uvicorn.Server(uvicorn.Config(websocket_server.app, **{**options, "port": 0, "log_level": "error"}))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        while not server.started:
            time.sleep(0.05)
        port = server.servers[0].sockets[0].getsockname()[1]
        with connect(f"ws://127.0.0.1:{port}/ws/sim") as ws:
            ws.send("é" * 150_000)                           # allowed size: an answer, not a closed connection
            assert "not valid JSON" in ws.recv(timeout=10)
            ws.send("x" * (websocket_server.MAX_WS_MESSAGE_BYTES + 1))
            with pytest.raises(ConnectionClosed) as closed:
                ws.recv(timeout=10)
            assert closed.value.rcvd.code == 1009            # "message too big"
    finally:
        server.should_exit = True
        thread.join(10)


# ── Wording ───────────────────────────────────────────────────

def broken(*_, **__):
    raise TypeError(INTERNAL)


def test_only_messages_for_users_are_shown(caplog):
    assert errors.describe(ScenarioError("Two bodies overlap"), "Failed.") == "Two bodies overlap"
    shown = errors.describe(TypeError(INTERNAL), "That did not work.")
    assert shown.startswith("That did not work.") and "NoneType" not in shown
    assert INTERNAL in caplog.text                           # the details are not lost


def test_internal_errors_stay_out_of_the_stream(client, monkeypatch):
    with client.websocket_connect("/ws/sim") as ws:
        ws.send_json({"action": "start", "prompt": "binary star system"})
        until(ws, "frame")
        ws.send_json({"action": "pause"})
        until_status(ws, "Paused")
        monkeypatch.setattr(rebound_engine.ReboundEngine, "get_orbital_elements", broken)
        ws.send_json({"action": "get_elements"})
        assert until(ws, "error")["message"].startswith("The request could not be carried out.")
        monkeypatch.setattr(orbital_accuracy, "compute_accuracy", broken)
        ws.send_json({"action": "get_accuracy"})
        assert until(ws, "accuracy")["data"]["error"].startswith("The accuracy could not be checked.")
        monkeypatch.setattr(rebound_engine.ReboundEngine, "step", broken)
        ws.send_json({"action": "resume"})
        message = until(ws, "error")["message"]
        assert message.startswith("Simulation error") and "operand" not in message
        monkeypatch.setattr(simulation_service, "load_scenario", broken)
        ws.send_json({"action": "start", "prompt": "earth moon"})
        assert until(ws, "error")["message"].startswith("The simulation could not be started.")


def test_internal_errors_stay_out_of_the_rest_api(client, monkeypatch):
    monkeypatch.setattr(simulation_service, "load_horizons", broken)
    monkeypatch.setattr(chat_service, "retrieve", broken)
    replies = [client.get("/api/accuracy"), client.get("/api/horizons"),
               client.post("/api/chat", json={"message": "What is the orbit of Mars?"})]
    assert [r.status_code for r in replies] == [500, 500, 200]
    assert not any("operand" in r.text for r in replies)
    monkeypatch.setattr(chat_service, "answer", broken)
    with TestClient(websocket_server.app, raise_server_exceptions=False) as calm:
        reply = calm.post("/api/chat", json={"message": "hello"})
    assert reply.status_code == 500 and reply.json()["error"].startswith("The server could not complete")


def test_a_rejected_rest_request_says_why(client):
    reply = client.post("/api/chat", json={}).json()
    assert reply["error"].startswith("message:") and reply["detail"]
    broken_json = client.post("/api/chat", content="{oops", headers={"content-type": "application/json"})
    assert broken_json.status_code == 422 and "not valid JSON" in broken_json.json()["error"]


def test_positions_that_become_infinite_are_explained():
    engine = rebound_engine.binary_star_system()
    engine.sim.particles[0].x = math.nan
    with pytest.raises(rebound_engine.SimulationStalled, match="too close"):
        engine.step()
