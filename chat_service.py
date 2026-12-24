"""
Answers chat questions for both API servers.

Each answer says where it came from:
  answer_type  "ai"          written by the language model from the listed sources
               "database"    the retrieved entries themselves (no language model)
               "calculated"  computed values only
               "none"        nothing relevant was found, so nothing was made up
  sources      numbered entries the model was given; [n] in the text refers to them
  notes        assumptions and problems the user should know about
"""
import logging
import re
import threading

import config
from intent_parser import (answer_with_rag, mentioned_bodies, parse_intent, parse_intent_rules,
                           unknown_intent)
from ollama_client import OllamaError
from physics_engine import SOLAR_SYSTEM, compute_hohmann, compute_multi_orbit, compute_orbit
from query_rag import is_orbital_query, retrieve

log = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 2000
OUTSIDE_DOMAIN = ("I specialize in orbital mechanics. Ask about planet orbits, transfers, Lagrange points, "
                  "Kepler's laws, exoplanets, comets or asteroids, or tell me to simulate anything!")
NOTHING_FOUND = ("I couldn't find anything about that in my data, so I won't guess. "
                 "Try naming a planet, comet, exoplanet or orbital concept.")
_SIM_RE = re.compile(r"\b(simulat\w+|show|animate|visuali[sz]e|watch|run|model)\b", re.I)
_CITATION_RE = re.compile(r"\s?\[(\d+(?:\s*,\s*\d+)*)\]")
_NUMBER_RE = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?:e[+-]?\d+)?", re.I)
_plot_lock = threading.Lock()       # pyplot keeps global state


def _reply(text, answer_type, **extra):
    return {"text": text, "plot": None, "data": None, "intent": None, "sim_prompt": None,
            "sources": [], "answer_type": answer_type, "model": None, "notes": [], **extra}


# ── CALCULATIONS ──────────────────────────────────────────────

def _transfer_pair(message):
    """(from, to, note) for a transfer request."""
    bodies = [b for b in mentioned_bodies(message) if b in SOLAR_SYSTEM]
    if len(bodies) >= 2:
        # "to Mars from Earth" names the destination first
        if re.search(rf"\bfrom\s+{bodies[1]}\b", message.lower()):
            bodies[:2] = bodies[1], bodies[0]
        return bodies[0], bodies[1], None
    if not bodies:
        return "earth", "mars", "No planets were named, so Earth to Mars is shown as the example."
    body = bodies[0]
    if body == "earth":
        return "earth", "mars", "No destination was named, so Mars is assumed."
    if re.search(rf"\bfrom\s+{body}\b", message.lower()):
        return body, "earth", "No destination was named, so Earth is assumed."
    return "earth", body, "No starting planet was named, so Earth is assumed."


def _calculate(message, intent, always_plot_body):
    """
    Numbers and a plot for the request, or None.
    Returns {"title", "text", "data", "plot": function, "notes"}.
    """
    import visualizer
    low = message.lower()
    body, kind = intent.get("body") or "", intent.get("intent")

    if intent.get("action") == "transfer" or "hohmann" in low:
        origin, target, note = _transfer_pair(message)
        t = compute_hohmann(origin, target)
        if t:
            text = (f"Hohmann transfer from {origin.title()} to {target.title()}: "
                    f"transfer time {t['transfer_days']} days; "
                    f"departure delta-v {t['delta_v1_km_s']} km/s; arrival delta-v {t['delta_v2_km_s']} km/s; "
                    f"total {t['total_delta_v_km_s']} km/s. Heliocentric leg only, "
                    "assuming circular, coplanar planet orbits.")
            keys = ("from", "to", "transfer_days", "delta_v1", "delta_v2", "total_delta_v",
                    "delta_v1_km_s", "delta_v2_km_s", "total_delta_v_km_s")
            return {"title": f"Hohmann transfer {origin.title()} to {target.title()}", "text": text,
                    "data": {k: t[k] for k in keys}, "plot": lambda: visualizer.plot_hohmann(t),
                    "notes": [n for n in (note, "The transfer assumes circular, coplanar planet orbits and "
                                          "leaves out escaping from and capture by the planets.") if n]}

    if body in SOLAR_SYSTEM and (kind in ("simulate", "plot") or always_plot_body):
        period = SOLAR_SYSTEM[body]["period"]
        asked = intent.get("duration_days")
        days, notes = asked or period, []
        if days > 3 * period:                 # further orbits only retrace the same ellipse
            days = 3 * period
            notes.append(f"The plot covers three orbits ({days:.0f} days) instead of {asked:.0f} days, "
                         "because later orbits retrace the same path.")
        notes.append("The plot is a two-body orbit starting at perihelion, not today's position.")
        orbit = compute_orbit(body, duration_days=days)
        e = orbit["elements"]
        text = (f"{body.title()} orbit: semi-major axis {e['semi_major_axis_au']} AU, "
                f"eccentricity {e['eccentricity']}, period {e['period_days']} days, "
                f"perihelion {e['perihelion_au']} AU, aphelion {e['aphelion_au']} AU; "
                f"over the plotted {days:.0f} days the speed ranges from {e['min_speed_km_s']} "
                f"to {e['max_speed_km_s']} km/s.")
        return {"title": f"{body.title()} two-body orbit", "text": text, "data": e, "notes": notes,
                "plot": lambda: visualizer.plot_orbit(orbit, f"{body.title()} — {days:.0f}d Trajectory")}

    if "solar system" in low or "all planets" in low:
        names = ["mercury", "venus", "earth", "mars", "jupiter", "saturn"]
        orbits = [o for n in names for o in compute_multi_orbit([n], SOLAR_SYSTEM[n]["period"])]
        text = "Planet orbits: " + "; ".join(
            f"{o['body'].title()} {o['elements']['semi_major_axis_au']} AU, "
            f"{o['elements']['period_days']} days" for o in orbits) + "."
        return {"title": "Planet orbits", "text": text, "data": {o["body"]: o["elements"] for o in orbits},
                "plot": lambda: visualizer.plot_multi_orbit(orbits, "Inner & Outer Solar System"),
                "notes": ["Uranus and Neptune are left out of the plot so the inner orbits stay visible. "
                          "Planets are drawn at perihelion, not at today's positions."]}
    return None


# ── GROUNDING CHECKS ──────────────────────────────────────────

def _check_citations(text, count):
    """Remove citations of sources that do not exist. Returns (text, cited numbers)."""
    cited = set()

    def fix(match):
        valid = [n for n in map(int, match.group(1).split(",")) if 1 <= n <= count]
        cited.update(valid)
        return f" [{', '.join(map(str, valid))}]" if valid else ""
    return _CITATION_RE.sub(fix, text).strip(), cited


def _numbers(text):
    out = []
    for token in _NUMBER_RE.findall(text):
        try:
            out.append((token, float(token.replace(",", ""))))
        except ValueError:
            pass
    return out


def unsupported_numbers(answer, context):
    """Numbers in the answer that the context does not contain (1% rounding allowed)."""
    known = [v for _, v in _numbers(context)]
    missing = []
    for token, value in _numbers(_CITATION_RE.sub("", answer)):
        trivial = value.is_integer() and value <= 10          # "2 burns", list numbering
        if not trivial and not any(abs(value - k) <= 0.01 * abs(k) for k in known):
            missing.append(token)
    return list(dict.fromkeys(missing))


# ── ENTRY POINT ───────────────────────────────────────────────

def answer(message, always_plot_body=False):
    """Answer one chat message. Never raises."""
    message = (message or "").strip()[:MAX_MESSAGE_CHARS]
    if not message or not is_orbital_query(message):
        return _reply(OUTSIDE_DOMAIN, "none")
    try:
        return _answer(message, always_plot_body)
    except Exception as exc:
        log.exception("Chat failed")
        return _reply(f"Error: {exc}", "none")


def _answer(message, always_plot_body):
    found = retrieve(message)
    # An unclear request goes to the model only if there is something to answer with
    intent = parse_intent_rules(message) or (
        parse_intent(message) if found["documents"] else unknown_intent())
    calc = _calculate(message, intent, always_plot_body)
    notes = list(calc["notes"]) if calc else []
    if not found["database"]:
        notes.append(f"Searching the built-in notes only. {found['message']}")

    entries = []
    if calc:
        entries.append({"title": calc["title"], "text": calc["text"], "kind": "calculated",
                        "source": "Computed for this question by physics_engine.py"})
    entries += [{"title": d["title"], "text": d["text"], "kind": "retrieved", "source": d["source"]}
                for d in found["documents"]]

    plot = None
    if calc:
        try:
            with _plot_lock:
                plot = calc["plot"]()
        except Exception as exc:
            log.exception("Plot failed")
            notes.append(f"The plot could not be drawn ({exc}).")

    common = {"plot": plot, "data": calc["data"] if calc else None, "intent": intent,
              "sim_prompt": message if _SIM_RE.search(message) else None, "notes": notes}
    if not entries:
        text = "Starting that simulation." if common["sim_prompt"] else NOTHING_FOUND
        return _reply(text, "none", **common)

    sources = [{"n": i, "title": e["title"], "source": e["source"], "kind": e["kind"], "cited": False}
               for i, e in enumerate(entries, 1)]
    context = "\n\n".join(
        f"[{i}] {'CALCULATED: ' if e['kind'] == 'calculated' else ''}{e['text']}"
        for i, e in enumerate(entries, 1))
    try:
        text, cited = _check_citations(answer_with_rag(message, context), len(entries))
        for s in sources:
            s["cited"] = s["n"] in cited
        missing = unsupported_numbers(text, context + " " + message)
        if missing:
            notes.append("Not found in the sources, so check before relying on it: "
                         + ", ".join(missing[:6]))
        return _reply(text, "ai", **{**common, "sources": sources, "model": config.MODEL})
    except OllamaError as exc:
        notes.append(f"{exc}. Showing the source data itself.")
        shown = entries[:3]
        for s in sources[:3]:
            s["cited"] = True
        return _reply("\n\n".join(f"{e['text']} [{i}]" for i, e in enumerate(shown, 1)),
                      "calculated" if all(e["kind"] == "calculated" for e in shown) else "database",
                      **{**common, "sources": sources[:3]})
