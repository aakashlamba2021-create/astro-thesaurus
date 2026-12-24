"""
Settings shared by all modules. Every value can be overridden with an
environment variable; the defaults run everything locally.
"""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATASETS = os.path.join(BASE_DIR, "datasets")

# 127.0.0.1 rather than "localhost": on Windows the latter tries IPv6 first and
# adds about two seconds to every request, because Ollama listens on IPv4 only.
OLLAMA_BASE = os.environ.get("ASTRO_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
MODEL = os.environ.get("ASTRO_MODEL", "llama3.1")
OLLAMA_TIMEOUT = float(os.environ.get("ASTRO_OLLAMA_TIMEOUT", "120"))

# Anchored to the project folder, so the database is found from any directory
CHROMA_PATH = os.environ.get("ASTRO_CHROMA_PATH", os.path.join(BASE_DIR, "chroma_db"))
COLLECTION = "orbital_dynamics"

# Only this computer by default. Use ASTRO_HOST=0.0.0.0 to serve a network, and
# list the page origins that may call the API in ASTRO_CORS_ORIGINS.
HOST = os.environ.get("ASTRO_HOST", "127.0.0.1")
PORT = int(os.environ.get("ASTRO_PORT", "8000"))
CORS_ORIGINS = [o.strip().rstrip("/") for o in
                os.environ.get("ASTRO_CORS_ORIGINS", "").split(",") if o.strip()]
# Host names, besides this computer's own, under which the servers may be opened
ALLOWED_HOSTS = {h.strip().lower().rstrip(".") for h in
                 os.environ.get("ASTRO_ALLOWED_HOSTS", "").split(",") if h.strip()}
LOCAL_ORIGIN_REGEX = r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?"
