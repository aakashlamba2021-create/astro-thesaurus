"""Static checks of the web pages: scripts parse, and every element they use exists."""
import json
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGES = ["index_rebound.html", "index_v2.html"]
# Created while running, or looked up defensively
DYNAMIC = {"typing", "preset-menu"}


def script(page):
    return "\n".join(re.findall(r"<script>(.*?)</script>", (ROOT / page).read_text(encoding="utf-8"), re.S))


@pytest.mark.parametrize("page", PAGES)
def test_scripts_parse(page, tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    file = tmp_path / "page.js"
    file.write_text(script(page), encoding="utf-8")
    result = subprocess.run([node, "--check", str(file)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("page", PAGES)
def test_every_element_the_script_uses_exists(page):
    html = (ROOT / page).read_text(encoding="utf-8")
    used = set(re.findall(r"getElementById\('([^']+)'\)", script(page)))
    present = set(re.findall(r'\bid="([^"]+)"', html))
    assert used - present - DYNAMIC == set()


def test_page_handles_every_message_the_server_sends():
    server = (ROOT / "websocket_server.py").read_text(encoding="utf-8")
    sent = set(re.findall(r'\.send\("(\w+)"', server))
    handled = set(re.findall(r"msg\.type === '(\w+)'", script("index_rebound.html")))
    assert sent and sent <= handled


def test_server_and_model_text_is_never_inserted_as_html():
    values = re.findall(r"innerHTML\s*\+?=\s*(.*)", script("index_rebound.html"))
    assert values and all(re.fullmatch(r"'[^']*';", v.strip()) for v in values)


# ── Controls follow the server (the page's script run by Node.js) ──

def play(steps, tmp_path):
    """State of the controls after `steps`, JavaScript that uses the `page` object of page_harness.js."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    file = tmp_path / "page.js"
    file.write_text(script("index_rebound.html"), encoding="utf-8")
    result = subprocess.run([node, str(ROOT / "tests" / "page_harness.js"), str(file), steps],
                            capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.splitlines()[-1])


RUNNING = "page.start('earth moon'); page.run('Earth-Moon'); "
CANCELLED = RUNNING + "page.start('something slow'); page.$('sim-go').fire('click'); "


def test_a_running_simulation_can_be_paused_and_checked(tmp_path):
    state = play(RUNNING + "page.$('btn-pause').fire('click'); page.$('btn-accuracy').fire('click');", tmp_path)
    assert state["sent"][-2:] == ["pause", "get_accuracy"]
    assert "Play" in state["pause"] and state["accuracyDisabled"] and state["scenario"] == "EARTH-MOON"


@pytest.mark.parametrize("button", ["btn-pause", "btn-accuracy", "btn-elems"])
def test_controls_do_nothing_after_cancel(tmp_path, button):
    state = play(CANCELLED + f"page.$('{button}').fire('click');", tmp_path)
    assert state["sent"][-1] == "stop"                  # nothing was asked of a simulation that is gone
    assert "Play" in state["pause"] and not state["accuracyDisabled"] and "Checking" not in state["accuracy"]
    assert "tart a simulation first" in state["status"]
    assert state["scenario"] == "—" and state["empty"] == ""


@pytest.mark.parametrize("reply", ["{type: 'error', message: 'This request needs the language model'}",
                                   "{type: 'status', message: 'Nothing is running'}"])
def test_controls_recover_when_the_server_has_no_simulation(tmp_path, reply):
    first = "page.start('unknown');" if "error" in reply else "page.$('btn-accuracy').fire('click');"
    state = play(RUNNING + first + f"page.ws().reply({reply});", tmp_path)
    assert "Play" in state["pause"] and not state["accuracyDisabled"] and state["go"] == "▶"
    assert state["scenario"] == "—"


def test_a_scenario_that_arrives_after_cancel_is_cleared(tmp_path):
    state = play(CANCELLED + "page.run('Late'); page.ws().reply({type: 'status', message: 'Stopped'});", tmp_path)
    assert "Play" in state["pause"] and state["scenario"] == "—"


def test_cancel_does_not_disturb_the_next_start(tmp_path):
    state = play(CANCELLED + "page.start('next'); page.ws().reply({type: 'status', message: 'Stopped'});", tmp_path)
    assert state["go"] == "✕"
    assert "Pause" in play(CANCELLED + "page.start('next'); page.run('Next');", tmp_path)["pause"]


REPORT = "page.ws().reply({type: 'accuracy', data: {error: 'REPORT', metrics: {}}});"


def test_accuracy_report_is_shown_only_when_expected(tmp_path):
    asked = RUNNING + "page.$('btn-accuracy').fire('click'); "
    before = play(asked, tmp_path)
    after = play(asked + REPORT, tmp_path)
    assert before["accuracyDisabled"] and not after["accuracyDisabled"] and after["messages"] > before["messages"]
    # A new start frees the button, and the old report no longer appears
    replaced = asked + "page.start('solar system'); "
    assert not play(replaced, tmp_path)["accuracyDisabled"]
    assert play(replaced + REPORT, tmp_path)["messages"] == play(replaced, tmp_path)["messages"]
