"""One place that talks to Ollama, with errors a user can act on."""
import json

import requests

import config


class OllamaError(RuntimeError):
    """`kind` is one of: unavailable, model_missing, timeout, bad_response."""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


def generate(prompt, system=None, *, json_mode=False, num_predict=500, temperature=0.1,
             timeout=None, model=None):
    """Return the model's text. Raises OllamaError instead of returning error strings."""
    model = model or config.MODEL
    payload = {
        "model": model, "prompt": prompt, "stream": False,
        "options": {"temperature": temperature, "num_predict": num_predict},
    }
    if system:
        payload["system"] = system
    if json_mode:
        payload["format"] = "json"
    try:
        response = requests.post(f"{config.OLLAMA_BASE}/api/generate", json=payload,
                                 timeout=(3, timeout or config.OLLAMA_TIMEOUT))
    except requests.exceptions.ReadTimeout:
        raise OllamaError("timeout", f"The language model ({model}) did not answer in time") from None
    except requests.exceptions.RequestException:
        raise OllamaError("unavailable", "Ollama is not running. Start it, then try again "
                                         "(https://ollama.com/download)") from None
    if response.status_code == 404:
        raise OllamaError("model_missing", f"Ollama is running but the model {model!r} is not "
                                           f"installed. Run: ollama pull {model}")
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code != 200 or body.get("error"):
        raise OllamaError("bad_response", f"Ollama error: {body.get('error') or response.status_code}")
    text = (body.get("response") or "").strip()
    if not text:
        raise OllamaError("bad_response", "The language model returned an empty answer")
    return text


def extract_json(text):
    """Parse the JSON object in a model reply, tolerating fences and chatter."""
    start = text.find("{")
    if start == -1:
        raise ValueError("no JSON object in the model's reply")
    value, _ = json.JSONDecoder().raw_decode(text[start:])
    if not isinstance(value, dict):
        raise ValueError("the model's reply is not a JSON object")
    return value


def status(timeout=2):
    """{"running", "model", "model_installed", "message"} for health checks."""
    out = {"running": False, "model": config.MODEL, "model_installed": False, "message": None}
    try:
        tags = requests.get(f"{config.OLLAMA_BASE}/api/tags", timeout=timeout).json()
    except (requests.exceptions.RequestException, ValueError):
        out["message"] = "Ollama is not running"
        return out
    out["running"] = True
    names = {m.get("name", "") for m in tags.get("models", [])}
    out["model_installed"] = config.MODEL in names or f"{config.MODEL}:latest" in names
    if not out["model_installed"]:
        out["message"] = f"Model not installed. Run: ollama pull {config.MODEL}"
    return out
