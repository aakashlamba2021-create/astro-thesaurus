"""
Understands what the user is asking for, and phrases answers with the language
model. Common requests are recognised by rules, which is instant, predictable
and works without Ollama; only unclear ones are sent to the model.
"""
import logging
import re

import config
import ollama_client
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
        if re.search(pattern, text):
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
