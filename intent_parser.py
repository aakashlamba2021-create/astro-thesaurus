"""
Understands what the user is asking for, and phrases answers with the language
model. Common requests are recognised by rules, which is instant, predictable
and works without Ollama; only unclear ones are sent to the model.
"""
import logging
import re

import config
import ollama_client
from errors import UserError
from ollama_client import OllamaError

log = logging.getLogger(__name__)

OLLAMA_URL = f"{config.OLLAMA_BASE}/api/generate"
MODEL = config.MODEL        # set ASTRO_MODEL to use another Ollama model

BODIES = ("sun", "mercury", "venus", "earth", "mars", "jupiter", "saturn", "uranus", "neptune")
_INTENTS = {"simulate", "query", "explain", "plot", "compare", "unknown"}
_ACTIONS = {"orbit", "transfer", "lagrange", "resonance", "flyby", "explain", "list"}
_DAYS = {"day": 1, "week": 7, "month": 30.44, "year": 365.25, "yr": 365.25}


def ask_ollama(prompt, system=None):
    """The model's answer, or a string starting with "Ollama error:"."""
    try:
        return ollama_client.generate(prompt, system)
    except OllamaError as e:
        return f"Ollama error: {e}"


def mentioned_bodies(text):
    """Planets (and the Sun) in the order the user wrote them."""
    found = [(m.start(), b) for b in BODIES if (m := re.search(rf"\b{b}\b", text.lower()))]
    return [b for _, b in sorted(found)]


# ── TRANSFERS (shared by the chat and the simulator) ──────────

_PHYSICAL = r"mass|heat|energy|momentum|charge|radiative|radiation|data"
_NOT_A_TRANSFER_ORBIT = re.compile(
    rf"\b({_PHYSICAL})[ -]transfers?\b|\btransfers? (?:of )?({_PHYSICAL})\b", re.I)
_TRANSFER = re.compile(r"\b(hohmann|transfers?)\b", re.I)
# Places people ask to fly to that the transfer calculation does not cover
_OTHER_PLACES = (r"moons?|luna|sun|pluto|charon|ceres|vesta|pallas|eris|haumea|makemake|sedna|phobos|deimos|"
                 r"io|europa|ganymede|callisto|titan|enceladus|triton|halley|comets?|asteroids?|asteroid belt|"
                 r"leo|geo|gto|geostationary|geosynchronous|low earth orbit|proxima|alpha centauri|exoplanets?")
_TO = r"(?:to|towards?|into|onto|reach)"
_FILLER = r"[\s-]+(?:the\s+)?(?:planet\s+)?"
# After "from"/"to", these do not name a place
_NOT_A_PLACE = (r"an?|the|another|other|one|its|their|his|her|my|your|this|that|orbits?|planets?|low|lower|high|"
                r"higher|inner|outer|get|go|fly|travel|move|reach|calculate|compute|find|show|see|simulate|"
                r"launch|send|be|do|make|use|save|study|explore|visit|see|learn|where|here|there|scale|start|scratch|"
                r"first|today|now|rest|circular|elliptical|" + "|".join(BODIES))


class UnsupportedTransfer(UserError):
    """The transfer asked for is not one between two planets; the message says so."""


def physical_transfer(text):
    """'mass' for "mass transfer between two stars", else None. Not a spacecraft transfer."""
    if re.search(r"\bhohmann\b", text, re.I):
        return None
    m = _NOT_A_TRANSFER_ORBIT.search(text)
    return (m.group(1) or m.group(2)).lower() if m else None


def is_transfer_request(text):
    """True for spacecraft transfers, False for mass or heat transfer."""
    return bool(_TRANSFER.search(text)) and not physical_transfer(text)


def transfer_endpoints(text):
    """
    (origin, target, note) of a transfer between two planets, in lower case.

    "from X" and "to X" decide the direction; without them the order of the
    names does. `note` says what was assumed, or is None. Raises
    UnsupportedTransfer rather than answering for other bodies.
    """
    low = text.lower()
    planets = [b for b in mentioned_bodies(low) if b != "sun"]

    def named_after(word):
        return next((p for p in planets if re.search(rf"\b{word}{_FILLER}{p}\b", low)), None)

    other = re.search(rf"\b(?:from|between|and|{_TO}){_FILLER}({_OTHER_PLACES})\b", low)
    if not other and len(planets) < 2:
        other = re.search(rf"(?!\bsun\b)\b({_OTHER_PLACES})\b", low)
    if not other and len(planets) == 1:       # "from Earth to Kepler-22"
        other = re.search(rf"\b(?:from{_FILLER}{planets[0]}\s+{_TO}|{_TO}{_FILLER}{planets[0]}\s+from)\s+"
                          rf"(?:the\s+)?(?!(?:{_NOT_A_PLACE})\b)([a-z][\w-]*)", low)
    if other:
        raise UnsupportedTransfer(
            f"Transfers can only be calculated between two of the eight planets, not for {other.group(1)!r}. "
            "Try \"Hohmann transfer from Earth to Mars\".")

    origin, target = named_after("from"), named_after(_TO)
    if origin and origin == target:
        raise UnsupportedTransfer("A transfer needs two different planets.")
    rest = [p for p in planets if p not in (origin, target)]
    if len(planets) >= 2:
        if not target and origin:
            target = rest.pop(0)
        origin = origin or rest.pop(0)
        target = target or rest.pop(0)
        note = None
        if rest:
            note = (f"Only the leg from {origin.title()} to {target.title()} is calculated; "
                    f"{', '.join(p.title() for p in rest)} is left out.")
        return origin, target, note
    if not planets:
        return "earth", "mars", "No planets were named, so Earth to Mars is shown as the example."
    body = planets[0]
    if origin or (body == "earth" and not target):
        other_end = "mars" if body == "earth" else "earth"
        return body, other_end, f"No destination was named, so {other_end.title()} is assumed."
    other_end = "mars" if body == "earth" else "earth"
    return other_end, body, f"No starting planet was named, so {other_end.title()} is assumed."


def parse_intent_rules(user_input):
    """Rule-based intent, or None when the request is unclear."""
    text = user_input.lower()
    bodies = [b for b in mentioned_bodies(text) if b != "sun"]

    action = None
    for name, pattern in (("transfer", r"\b(hohmann|transfers?|delta[- ]?v)\b"),
                          ("lagrange", r"\b(lagrang\w+|trojans?|l[1-5])\b"),
                          ("resonance", r"\bresonan\w+\b"),
                          ("flyby", r"\b(fly[- ]?by|gravity assist|slingshot)\b"),
                          ("orbit", r"\b(orbit\w*|trajector\w+)\b")):
        if re.search(pattern, text) and not (name == "transfer" and physical_transfer(text)):
            action = name
            break

    if re.search(r"\b(simulate|animate|run|watch)\b", text):
        intent = "simulate"
    elif re.search(r"\b(plot|graph|draw|chart|show|visuali[sz]e)\b", text):
        intent = "plot"
    elif re.search(r"\b(compare|versus|vs|difference between)\b", text):
        intent = "compare"
    elif re.search(r"\b(explain|why|how (do|does|is|are|can)|what (is|are) (a|an|the)?|describe|define)\b", text):
        intent = "explain"
    elif re.search(r"\b(what|when|which|how (far|long|fast|big|many|much)|calculate|find|list)\b", text):
        intent = "query"
    else:
        intent = "query" if action else None       # "Hohmann transfer Earth to Mars"
    if intent is None or (action is None and not bodies):
        return None

    duration = None
    m = re.search(r"(\d+(?:\.\d+)?)[ -]*(day|week|month|year|yr)s?\b", text)
    if m:
        duration = round(float(m.group(1)) * _DAYS[m.group(2)])
    if action == "transfer" and len(bodies) > 1:
        try:
            bodies = list(transfer_endpoints(text)[:2])
        except UnsupportedTransfer:
            pass
    return {
        "intent": intent, "body": bodies[-1] if action == "transfer" and bodies
        else (bodies[0] if bodies else None),
        "action": action, "duration_days": duration,
        "reference": bodies[0] if action == "transfer" and len(bodies) > 1 else
        ("sun" if bodies else None),
        "plot_type": {"orbit": "orbit", "transfer": "trajectory"}.get(action)
        if intent in ("simulate", "plot") else None,
        "is_orbital": True,
    }


_INTENT_SYSTEM = """You are an orbital mechanics assistant parser.
Convert user input into JSON. Reply with ONLY valid JSON, nothing else.

JSON structure:
{
  "intent": "simulate|query|explain|plot|compare",
  "body": "planet or object name in lowercase or null",
  "action": "orbit|transfer|lagrange|resonance|flyby|explain|list",
  "duration_days": number or null,
  "reference": "sun|earth|jupiter or null",
  "plot_type": "orbit|histogram|phase|hr|trajectory or null",
  "is_orbital": true or false
}

Examples:
Input: "Simulate Mars orbit for 2 years"
Output: {"intent":"simulate","body":"mars","action":"orbit","duration_days":730,"reference":"sun","plot_type":"orbit","is_orbital":true}

Input: "What is a Hohmann transfer?"
Output: {"intent":"explain","body":null,"action":"transfer","duration_days":null,"reference":null,"plot_type":null,"is_orbital":true}

Input: "What is the best pizza topping?"
Output: {"intent":"unknown","body":null,"action":null,"duration_days":null,"reference":null,"plot_type":null,"is_orbital":false}
"""


def _clean_intent(raw):
    """Force a model reply into the documented schema."""
    def text(key, allowed=None):
        value = raw.get(key)
        value = value.strip().lower() if isinstance(value, str) else None
        return value if value and value != "null" and (allowed is None or value in allowed) else None
    duration = raw.get("duration_days")
    valid = isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration > 0
    return {
        "intent": text("intent", _INTENTS) or "unknown", "body": text("body"),
        "action": text("action", _ACTIONS), "duration_days": duration if valid else None,
        "reference": text("reference"), "plot_type": text("plot_type"),
        "is_orbital": raw.get("is_orbital") is True,
    }


def unknown_intent():
    return _clean_intent({})


def parse_intent(user_input):
    """
    Structured intent of a request: intent, body, action, duration_days,
    reference, plot_type, is_orbital. Never raises.
    """
    ruled = parse_intent_rules(user_input)
    if ruled:
        return ruled
    try:
        reply = ollama_client.generate(user_input, _INTENT_SYSTEM, json_mode=True, num_predict=200)
        return _clean_intent(ollama_client.extract_json(reply))
    except (OllamaError, ValueError) as exc:
        log.info("Intent model unavailable or unclear: %s", exc)
        return unknown_intent()


def build_rag_prompt(user_question, rag_context):
    """Prompt that restricts the model to the numbered reference data."""
    return f"""You are an expert in orbital mechanics and astronomy.
Answer the question using ONLY the numbered reference data below.
After each fact, cite the entry it came from, like [1].
Copy numbers and units exactly. Do not add facts from memory.
Entries marked CALCULATED are results computed for this question.
Keep the answer under 150 words.
If the data does not contain the answer, say "I don't have that data."

REFERENCE DATA:
{rag_context}

QUESTION: {user_question}

ANSWER:"""


def answer_with_rag(user_question, rag_context):
    """Answer grounded in the given context. Raises OllamaError."""
    return ollama_client.generate(build_rag_prompt(user_question, rag_context), num_predict=400)


if __name__ == "__main__":
    print(ollama_client.status())
    for q in ("Simulate Mars orbit for 2 years", "What is a Hohmann transfer?",
              "Show Earth to Mars transfer orbit", "What is the weather today?"):
        print(f"{q}\n   {parse_intent(q)}")
