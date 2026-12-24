"""Static checks of the web pages: scripts parse, and every element they use exists."""
import calendar
import csv
import io
import json
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGES = ["index_rebound.html", "archive/index_v2.html"]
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


def test_the_retired_page_leads_to_the_current_one():
    html = (ROOT / "index_v2.html").read_text(encoding="utf-8")
    assert 'http-equiv="refresh"' in html and '<a href="index_rebound.html">' in html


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


# ── Dates, history, export and the custom system editor ──

def evaluate(code, tmp_path, before=""):
    """Value of a JavaScript expression inside the page's script."""
    return play(before + f"page.result = page.js({json.dumps(code)});", tmp_path)["result"]


def test_date_steps_respect_month_lengths_and_the_allowed_range(tmp_path):
    steps = [("2021-01-31", 1, "month", "2021-02-28"), ("2020-01-31", 1, "month", "2020-02-29"),
             ("2020-02-29", 1, "year", "2021-02-28"), ("2021-01-15", -1, "month", "2020-12-15"),
             ("1900-02-28", 1, "day", "1900-03-01"), ("1600-01-01", -1, "day", "1600-01-01"),
             ("2500-12-31", 1, "year", "2500-12-31")]
    calls = ", ".join(f"shiftDate('{day}', {n}, '{unit}')" for day, n, unit, _ in steps)
    assert evaluate(f"[{calls}]", tmp_path) == [expected for *_, expected in steps]


def test_the_date_bar_asks_for_that_date(tmp_path):
    state = play("page.$('date-day').value = '2020-12-21'; page.$('date-time').value = '18:20';"
                 "page.$('date-paused').checked = true; page.$('date-show').fire('click');"
                 "page.ws().open(); page.result = page.message();", tmp_path)
    assert state["result"]["action"] == "start"
    assert state["result"]["date"] == "2020-12-21T18:20" and state["result"]["paused"] is True


def test_an_incomplete_date_is_not_sent(tmp_path):
    state = play(RUNNING + "page.$('date-day').value = ''; page.$('date-show').fire('click');", tmp_path)
    assert state["sent"].count("start") == 1 and "Choose a complete date" in state["status"]


SAMPLES = """
var frame = function (t, name) {
  return { t: t, energy_drift: 1e-12, sample: { momentum_drift: 2e-13, elements: [{ name: name, primary: 'Star', a: 1 + t, e: 0.1 }] },
    bodies: [{ name: name, mass: 1, x: -1.5, y: 0, z: 0, vx: 0, vy: 1, vz: 0 }] };
};
clearHistory({ name: 'T', units: 'solar', epoch: '2020-01-01 00:00 UTC' });
"""


def test_history_starts_again_after_a_reset_and_keeps_long_runs_whole(tmp_path):
    result = evaluate(SAMPLES + """
        recordHistory(frame(0, 'P')); recordHistory(frame(5, 'P')); recordHistory(frame(5, 'P'));
        var before = simHistory.samples.length;
        recordHistory(frame(0, 'P'));
        var after = simHistory.samples.length;
        for (var i = 1; i < 20000; i++) recordHistory(frame(i, 'P'));
        [before, after, simHistory.samples.length, simHistory.samples[0].t, simHistory.samples[simHistory.samples.length - 1].t]
    """, tmp_path)
    before, after, count, first, last = result
    assert (before, after, first) == (2, 1, 0)
    assert 1000 <= count <= 3000 and last > 19900


def test_csv_has_units_dates_and_no_spreadsheet_formulas(tmp_path):
    csv_text = evaluate(SAMPLES + """
        recordHistory(frame(0, '=HYPERLINK("http://x")')); recordHistory(frame(1, 'A, "B"')); historyToCsv(simHistory)
    """, tmp_path)
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    assert [row["body"] for row in rows] == ["'=HYPERLINK(\"http://x\")", 'A, "B"']
    assert rows[0]["x_au"] == "-1.5"                    # negative numbers stay numbers
    assert rows[0]["date_utc"] == "2020-01-01T00:00:00.000Z" and rows[1]["date_utc"].startswith("2020-12-31T06:00")
    assert rows[1]["semi_major_axis_au"] == "2" and rows[1]["orbits"] == "Star" and rows[1]["period_yr"] == ""


def test_json_export_states_units_and_meaning(tmp_path):
    data = json.loads(evaluate(SAMPLES + "recordHistory(frame(0, 'P')); historyToJson(simHistory)", tmp_path))
    assert data["units"]["length"] == "AU" and data["simulation"]["epoch"].startswith("2020-01-01")
    assert len(data["samples"]) == 1 and any("not differences from the real system" in note for note in data["notes"])


def test_chart_shows_change_and_leaves_gaps_for_missing_orbits(tmp_path):
    series = evaluate(SAMPLES + """
        recordHistory(frame(0, 'P')); recordHistory(frame(1, 'Q')); recordHistory(frame(2, 'P'));
        elementSeries(simHistory, 'a_change', '')
    """, tmp_path)
    assert [s["name"] for s in series] == ["P", "Q"] and series[0]["color"] != series[1]["color"]
    assert series[0]["points"] == [[0, 0], [1, None], [2, pytest.approx(200)]]


def test_the_example_system_is_accepted_by_the_server(tmp_path):
    from simulation_service import custom_scenario
    state = play("page.$('editor-name').value = 'Mine'; page.$('editor-start').fire('click');"
                 "page.ws().open(); page.result = page.message();", tmp_path)
    bodies = state["result"]["custom_bodies"]
    assert bodies[2]["orbit"]["inclination_deg"] == 35 and bodies[2]["orbit"]["around"] == "Star"
    assert len(custom_scenario("Mine", bodies)["scenario"]["bodies"]) == 3


@pytest.mark.parametrize("change, words", [
    ("editorBodies[1].name = 'Star'", "Two bodies are called Star"),
    ("editorBodies[1].name = ' '", "Body 2 has no name"),
    ("editorBodies[1].mass = ''", "mass must be a number"),
    ("editorBodies[1].e = '1.5'", "Eccentricity e must be between 0 and 0.999"),
    ("editorBodies[1].around = ''", "Only one body can be the centre"),
    ("editorBodies[0].around = String(editorBodies[1].id)", "One body must be the centre"),
    ("editorBodies = []", "Add at least one body"),
], ids=["same-name", "no-name", "no-mass", "open-orbit", "two-centres", "no-centre", "empty"])
def test_the_editor_explains_what_is_wrong(tmp_path, change, words):
    assert words in evaluate(f"{change}; customBodies(editorBodies).error", tmp_path)


# ── Bodies panel and Display menu ──

def test_the_bodies_panel_lists_distances_and_follows_a_merger(tmp_path):
    rows = """page.$('body-list').children.map(r => [r.children[1].textContent, r.children[2].textContent])"""
    before = play(RUNNING + f"page.result = [{rows}, page.$('body-list-unit').textContent, page.$('detail-name').textContent]", tmp_path)
    # Distances are measured from the dominating body, and an orbiting body is chosen first
    assert before["result"] == [[["Star", ""], ["P", "1.000"]], "AU from Star", "P"]
    after = play(RUNNING + "page.js('simState.currentBodies = simState.currentBodies.slice(0, 1); updateBodies(true)');"
                 f"page.result = [{rows}, page.$('detail-name').textContent]", tmp_path)
    assert after["result"] == [[["Star", ""]], "Star"]


def test_body_facts_state_their_units(tmp_path):
    body = "{name: 'Earth', mass: 3.003e-6, x: 1, y: 0, z: 0, vx: 0, vy: 6.28319, vz: 0}"
    star = "{name: 'Sun', mass: 1, x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0}"
    element = "{primary: 'Sun', a: 1, e: 0.0167, inc: 0, P: 1}"
    solar, plain = evaluate(f"[true, false].map(s => {{ var b = [{star}, {body}]; return bodyFacts(b[1], mainBody(b), {element}, s); }})", tmp_path)
    solar, plain = dict(solar), dict(plain)
    assert solar["Distance from Sun"] == "1.000 AU" and solar["Speed"] == "29.79 km/s"      # Earth's mean speed: 29.78 km/s
    assert solar["Period"] == "1.000 yr" and solar["Mass"] == "1.000 Earths"
    assert plain["Distance from Sun"] == "1.000" and plain["Speed"] == "6.283"              # G = 1: no physical units


def test_comparable_masses_have_no_main_body(tmp_path):
    assert evaluate("mainBody([{name: 'A', mass: 1}, {name: 'B', mass: 0.8}])", tmp_path) is None


@pytest.mark.parametrize("button, setting", [
    ("btn-orbits", "simState.showOrbits"), ("btn-trail", "simState.showTrails"), ("btn-lbl", "simState.showLabels"), ("btn-glow", "simState.showGlow"),
    ("btn-speed-colors", "trailColorMode")])
def test_display_menu_switches_show_their_state(tmp_path, button, setting):
    got = play(f"""var b = page.$('{button}'), was = page.js('{setting}'); b.fire('click');
        page.result = [was, page.js('{setting}'), String(b.getAttribute('aria-pressed'))]""", tmp_path)["result"]
    assert got[1] is (not got[0]) and got[2] == str(got[1]).lower()


# ── Orbit lines: only where one mass dominates and the orbit is closed ──

SUN = "{name: 'Sun', type: 'star', mass: 1, x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0}"
CIRCULAR = 2 * 3.141592653589793


def body(name, mass, x, vy, y=0, vx=0, vz=0):
    return f"{{name: '{name}', type: 'planet', mass: {mass}, x: {x}, y: {y}, z: 0, vx: {vx}, vy: {vy}, vz: {vz}}}"


@pytest.mark.parametrize("bodies, drawn", [
    ([SUN, body("Earth", 3e-6, 1, CIRCULAR), body("Jupiter", 9.5e-4, 5.2, CIRCULAR / 5.2 ** 0.5)], ["Earth", "Jupiter"]),
    ([SUN, body("Second star", 0.5, 1, CIRCULAR * 1.2)], []),                                        # no mass dominates
    ([SUN, body("Comet", 1e-12, 1, CIRCULAR * 1.5)], []),                                            # faster than escape speed
    ([SUN, body("Rock", 1e-9, 1, 0.1)], []),                                                         # falls almost straight in
    ([SUN, body("Earth", 3e-6, 1, CIRCULAR), body("Moon", 3.7e-8, 1.00257, CIRCULAR + 0.215)], ["Earth"]),   # held by Earth
    ([body("A", 0, 1, 1), body("B", 0, 2, 1)], []),
])
def test_orbit_lines_are_drawn_only_where_they_are_true(tmp_path, bodies, drawn):
    assert evaluate(f"Object.keys(orbitLines([{', '.join(bodies)}], 'solar'))", tmp_path) == drawn


def test_an_orbit_line_has_the_right_shape_and_passes_through_the_body(tmp_path):
    # At perihelion 0.8 AU with e = 0.2: a = 1 AU, aphelion 1.2 AU, tilted by 30 degrees
    speed = CIRCULAR * ((1 + 0.2) / (1 - 0.2)) ** 0.5
    planet = body("P", 0, 0.8, speed * 0.75 ** 0.5, vz=speed * 0.5)
    points = evaluate(f"orbitLines([{SUN}, {planet}], 'solar').P.map(p => [p.x, p.y, p.z])", tmp_path)
    distances = [sum(c * c for c in p) ** 0.5 for p in points]
    assert points[0] == pytest.approx([0.8, 0, 0], abs=1e-6)
    assert min(distances) == pytest.approx(0.8, abs=1e-6) and max(distances) == pytest.approx(1.2, abs=1e-6)
    assert max(p[2] for p in points) / max(p[1] for p in points) == pytest.approx(3 ** -0.5, abs=1e-6)


def test_a_heavy_moon_and_its_planet_share_a_centre_of_mass(tmp_path):
    # Mass ratio 0.015 on a circle of radius 1: both circle a point 0.015/1.015 from the main body
    moon = body("M", 0.015, 1, (4 * 3.141592653589793 ** 2 * 1.015) ** 0.5)
    points = evaluate(f"orbitLines([{SUN}, {moon}], 'solar').M.map(p => [p.x, p.y])", tmp_path)
    centre = 0.015 / 1.015
    assert all(((x - centre) ** 2 + y ** 2) ** 0.5 == pytest.approx(1 / 1.015, abs=1e-6) for x, y in points)


def test_labels_do_not_cover_each_other(tmp_path):
    boxes = evaluate("placeLabels([0, 1, 2].map(i => ({name: 'b' + i, x: 200 + 12 * i, y: 200, r: 4, w: 50})), 800, 600)", tmp_path)
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert a["x"] + a["w"] <= b["x"] or b["x"] + b["w"] <= a["x"] or a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"]


def test_natural_colours_change_the_drawing_and_not_the_data(tmp_path):
    got = evaluate("(() => { var b = {name: 'Earth', color: '#4fffb0'}; return [bodyColor(b), b.color, bodyColor({name: 'X', color: '#123456'})]; })()", tmp_path)
    assert got == ["#6fa8dc", "#4fffb0", "#123456"]


# ── Results under the view ──

def test_the_accuracy_report_keeps_every_number_and_its_meaning(tmp_path):
    report = ("{metrics: {energy: {value: 2e-16, unit: 'relative', measures: 'Numerical integration error', note: 'Small is good.'},"
              " position: {value: 33.27, unit: 'km', measures: 'Agreement with NASA', note: ''}, none: {value: null, measures: 'Nothing'}}}")
    cards = evaluate(f"(showAccuracy({report}), document.getElementById('dock-accuracy').children[0].children[0]"
                     ".children.map(card => card.children.map(part => part.textContent)))", tmp_path)
    assert cards == [["Energy", "2.0e-16 relative", "Numerical integration error. Small is good."],
                     ["Position", "33.27 km", "Agreement with NASA. "], ["None", "n/a", "Nothing. "]]


def test_elements_are_listed_with_the_body_they_orbit(tmp_path):
    rows = evaluate("(showElements([{name: 'P', primary: 'Star', a: 1.5, e: 0.00002, P: 1.8, inc: 3}, {name: 'X', error: 'unbound'}]),"
                    " document.getElementById('dock-elements').children[0].children.map(r => r.children.map(c => c.textContent)))", tmp_path)
    assert rows[1:] == [["P", "1.5000", "2.00e-5", "1.8000", "3.00", "Star"]]


def test_a_reset_removes_reports_of_the_earlier_run(tmp_path):
    got = play(RUNNING + "page.$('btn-accuracy').fire('click'); page.ws().reply({type: 'accuracy', data: {metrics: {energy: {value: 1, unit: '', measures: 'M'}}}});"
               "var full = page.$('dock-accuracy').hidden; page.$('btn-reset').fire('click');"
               "page.result = [full, page.$('dock-accuracy').hidden, page.$('dock-overtime').hidden]", tmp_path)["result"]
    assert got == [False, True, False]


# ── Calendar, editor preview and folded notes ──

@pytest.mark.parametrize("year, month", [(1600, 2), (1969, 7), (2000, 2), (2100, 2), (2500, 12)])
def test_the_calendar_puts_days_under_the_right_weekday(tmp_path, year, month):
    days = evaluate(f"monthDays({year}, {month - 1})", tmp_path)
    weekday, length = calendar.monthrange(year, month)          # Monday is 0
    assert days == [None] * weekday + list(range(1, length + 1))


def test_the_calendar_stays_inside_the_allowed_years(tmp_path):
    got = evaluate("[[1600, -1], [2500, 12], [1999, 12], [2000, -1]].map(p => (showMonth(p[0], p[1]), [calendar.year, calendar.month]))", tmp_path)
    assert got == [[1600, 0], [2500, 11], [2000, 0], [1999, 11]]


def test_a_day_picked_in_the_calendar_is_the_date_that_is_asked_for(tmp_path):
    message = play("page.js('showMonth(1969, 6)'); page.$('cal-days').children.filter(c => c.textContent === 20)[0].fire('click');"
                   "page.$('date-time').value = '20:17'; page.$('date-show').fire('click'); page.ws().open(); page.result = page.message()", tmp_path)["result"]
    assert message["date"] == "1969-07-20T20:17"


def test_the_editor_preview_matches_the_positions_the_server_computes(tmp_path):
    from simulation_service import custom_scenario
    bodies, preview = evaluate("(() => { var b = customBodies(editorBodies).bodies; return [b, previewSystem(b)]; })()", tmp_path)
    placed = {b["name"]: b for b in custom_scenario("Mine", bodies)["scenario"]["bodies"]}
    centre = placed["Star"]
    for shown in preview:
        real = placed[shown["name"]]
        assert [shown["x"], shown["y"]] == pytest.approx([real["x"] - centre["x"], real["y"] - centre["y"]], abs=1e-9)


def test_retrieved_notes_fold_into_the_sources(tmp_path):
    source = "[{n: 1, title: 'T', source: 'S', kind: 'calculated'}]"
    got = evaluate(f"[splitAnswer({{answer_type: 'database', text: 'Answer [1]\\n\\nNote [2]\\n\\nNote [3]', sources: {source}}}),"
                   f" splitAnswer({{answer_type: 'ai', text: 'One\\n\\nTwo', sources: {source}}}), splitAnswer({{answer_type: 'database', text: 'A\\n\\nB'}})]", tmp_path)
    # Nothing is dropped, and a language model's answer is never cut
    assert got == [["Answer [1]", "Note [2]\n\nNote [3]"], ["One\n\nTwo", ""], ["A\n\nB", ""]]
