"""One place that talks to Ollama, with errors a user can act on."""
import json
import time

import requests
import urllib3

import config


class OllamaError(RuntimeError):
    """`kind` is one of: unavailable, model_missing, timeout, bad_response."""
    user_facing = True

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


# A refused connection takes 2 s on Windows, and one chat message can need two
# calls. After one, further calls fail at once for a moment. status() always looks
# again, so a health check notices a restarted Ollama immediately.
OFF_MEMORY_SECONDS = 10
_off_until = {}             # base URL -> time.monotonic()


def _unavailable():
    return OllamaError("unavailable", "Ollama is not running. Start it, then try again "
                                      "(https://ollama.com/download)")


def _was_refused(exc):
    """No connection was made at all, unlike one that broke later."""
    reason = getattr(exc.args[0] if exc.args else None, "reason", None)
    return isinstance(reason, (urllib3.exceptions.NewConnectionError, urllib3.exceptions.ConnectTimeoutError))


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
    if time.monotonic() < _off_until.get(config.OLLAMA_BASE, 0):
        raise _unavailable()
    try:
        response = requests.post(f"{config.OLLAMA_BASE}/api/generate", json=payload,
                                 timeout=(3, timeout or config.OLLAMA_TIMEOUT))
    except requests.exceptions.ReadTimeout:
        raise OllamaError("timeout", f"The language model ({model}) did not answer in time") from None
    except requests.exceptions.RequestException as exc:
        if _was_refused(exc):
            _off_until[config.OLLAMA_BASE] = time.monotonic() + OFF_MEMORY_SECONDS
        raise _unavailable() from None
    if response.status_code == 404:
        raise OllamaError("model_missing", f"Ollama is running but the model {model!r} is not "
                                           f"installed. Run: ollama pull {model}")
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code != 200 or body.get("error"):
        raise OllamaError("bad_response", f"Ollama reported a problem: {str(body.get('error') or response.status_code)[:200]}")
    text = (body.get("response") or "").strip()
    if not text:
        raise OllamaError("bad_response", "The language model returned an empty answer")
    return text


def extract_json(text):
    """Parse the JSON object in a model reply, tolerating fences and chatter."""
    start = text.find("{")
    if start == -1:
        raise ValueError("no JSON object in the model's reply")
    try:
        value, _ = json.JSONDecoder().raw_decode(text[start:])
    except ValueError:
        raise ValueError("the model's reply is not valid JSON") from None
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
    _off_until.pop(config.OLLAMA_BASE, None)
    out["running"] = True
    names = {m.get("name", "") for m in tags.get("models", [])}
    out["model_installed"] = config.MODEL in names or f"{config.MODEL}:latest" in names
    if not out["model_installed"]:
        out["message"] = f"Model not installed. Run: ollama pull {config.MODEL}"
    return out
