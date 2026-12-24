"""
Retrieval for the chatbot.

retrieve() combines, in order:
  1. exact dataset rows and planet notes for objects named in the question
  2. vector search in ChromaDB, dropping matches that are not actually close
  3. keyword search over the curated notes when the database is unavailable

Every result carries its real source. The database is opened on first use, so a
missing one never stops the application from starting.
"""
import logging
import os
import re
import threading

import catalog
import config
from errors import describe
from knowledge_base import BY_ID, CURATED_SOURCE, PLANETS, keyword_search, title

log = logging.getLogger(__name__)

# Squared L2 distance between normalised embeddings: 0 = same, 2 = unrelated.
# Measured on this database: the right note scores 0.6-1.31, off-topic questions
# 1.4 and up. MAX_GAP also drops hits much weaker than the best one.
MAX_DISTANCE = 1.32
MAX_GAP = 0.4

ORBITAL_KEYWORDS = [
    "orbit", "orbital", "orbiting", "planet", "planetary", "star", "stellar", "comet", "asteroid",
    "kepler", "gravity", "gravitational", "trajectory", "trajectories", "ellipse", "elliptical",
    "perihelion", "aphelion", "periapsis", "apoapsis", "perigee", "apogee",
    "eccentricity", "eccentric", "inclination", "resonance", "resonant",
    "lagrange", "trojan", "transfer", "hohmann", "tidal", "tidally", "binary", "binaries",
    "moon", "satellite", "ephemeris", "ephemerides", "conjunction", "transit",
    "roche", "retrograde", "prograde", "semi-major", "semimajor", "exoplanet",
    "solar system", "mars", "earth", "jupiter", "saturn", "venus",
    "mercury", "uranus", "neptune", "pluto", "sun", "simulate", "simulation",
    "vis-viva", "vis viva", "escape velocity", "delta-v", "delta v", "launch window",
    "barycenter", "barycentre", "center of mass", "centre of mass", "hill sphere",
    "sphere of influence", "gravity assist", "slingshot", "flyby", "precession",
    "perturbation", "three-body", "three body", "n-body", "n body", "kozai", "black hole",
    "neutron star", "pulsar", "geostationary", "geosynchronous", "synodic", "sidereal",
    "spacecraft", "integrator", "rebound", "halley", "trappist", "proxima", "astronomical unit",
    "horizons", "angular momentum", "astronomy", "galaxy", "supernova", "james webb", "jwst",
]
# Whole words with an optional plural: "star" must not match "start"
_KEYWORD_RE = re.compile(
    r"(?<![a-z])(?:" + "|".join(re.escape(k) for k in sorted(ORBITAL_KEYWORDS, key=len, reverse=True))
    + r")(?:s|es|'s)?(?![a-z])", re.I)


# Moons described in the note of their planet
MOONS = {"phobos": "mars", "deimos": "mars", "io": "jupiter", "europa": "jupiter", "ganymede": "jupiter",
         "callisto": "jupiter", "mimas": "saturn"}
_MOON_RE = re.compile(rf"\b({'|'.join(MOONS)})\b", re.I)


class RagUnavailable(RuntimeError):
    """The knowledge database cannot be used; the message says how to fix it."""


_lock = threading.Lock()
_collection = None


def _embedding_function():
    """
    ChromaDB's own default embedding, with the model kept in memory. The default
    loads the model from disk again for every single search.
    """
    from chromadb import EmbeddingFunction
    from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2

    # ChromaDB ignores subclasses of its default, and accepts this one by its name
    class KeptInMemory(EmbeddingFunction):
        def __init__(self):
            self._embed = ONNXMiniLM_L6_V2()
            self._loading = threading.Lock()

        def __call__(self, input):
            with self._loading:             # searches run in several threads
                if "model" not in vars(self._embed):
                    return self._embed(input)
            return self._embed(input)

        @staticmethod
        def name():
            return "default"

        def get_config(self):
            return {}

        @staticmethod
        def build_from_config(config):
            return KeptInMemory()
    return KeptInMemory()


def get_collection():
    """Open the ChromaDB collection (once). Raises RagUnavailable."""
    global _collection
    with _lock:
        if _collection is not None:
            return _collection
        build = "Build it with: python rebuild_balanced.py"
        if not os.path.isdir(config.CHROMA_PATH):   # chromadb would create an empty one
            raise RagUnavailable(f"The knowledge database has not been built yet. {build}")
        try:
            import chromadb
            client = chromadb.PersistentClient(path=config.CHROMA_PATH)
            _collection = client.get_collection(config.COLLECTION, embedding_function=_embedding_function())
        except ImportError:
            raise RagUnavailable("The chromadb package is not installed. "
                                 "Run: pip install -r requirements.txt") from None
        except Exception as exc:
            log.warning("Could not open the database: %s", exc)
            raise RagUnavailable(f"The knowledge database could not be opened. {build}") from exc
        return _collection


def reset_connection():
    """Forget the open collection, e.g. after a rebuild."""
    global _collection
    with _lock:
        _collection = None


def status():
    """{"ready", "documents", "message"} for health checks. Never raises."""
    try:
        return {"ready": True, "documents": get_collection().count(), "message": None}
    except RagUnavailable as exc:
        return {"ready": False, "documents": 0, "message": str(exc)}
    except Exception as exc:                # rebuilt while we were running
        reset_connection()
        return {"ready": False, "documents": 0, "message": describe(exc, "The knowledge database could not be read.")}


def is_orbital_query(text):
    """True if the question is about orbits or astronomy."""
    return bool(_KEYWORD_RE.search(text) or _MOON_RE.search(text)) or bool(catalog.find_exoplanet_host(text))


def _search(question, n_results, doc_type=None):
    """Vector search. Returns [{"id","text","type","source","title","distance"}]."""
    kwargs = {"where": {"type": doc_type}} if doc_type else {}
    for attempt in (1, 2):
        collection = get_collection()
        try:
            r = collection.query(query_texts=[question], n_results=n_results, **kwargs)
            break
        except Exception as exc:
            reset_connection()              # the collection was probably rebuilt
            if attempt == 2:
                log.warning("Database query failed: %s", exc)
                raise RagUnavailable("The knowledge database could not be searched") from exc
    out = []
    for cid, text, meta, dist in zip(r["ids"][0], r["documents"][0],
                                     r["metadatas"][0], r["distances"][0]):
        meta = meta or {}
        out.append({"id": cid, "text": text, "type": meta.get("type", "unknown"),
                    "source": meta.get("source", "unknown"),
                    "title": meta.get("title") or title(text), "distance": dist})
    return out


def _curated(doc):
    return {**doc, "source": CURATED_SOURCE, "title": title(doc["text"])}


def retrieve(question, limit=6):
    """
    Documents relevant to the question, best first.

    Returns {"documents": [...], "database": bool, "message": str | None}.
    """
    q = question.lower()
    docs = [{**d, "title": title(d["text"])} for d in catalog.lookup(question)]
    hosts = {MOONS[m] for m in _MOON_RE.findall(q)}
    docs += [_curated(BY_ID[f"concept_{p}"]) for p in PLANETS if p in hosts or re.search(rf"\b{p}\b", q)]
    exact_types = {d["type"] for d in docs}
    database, message = True, None

    try:
        hits = _search(question, 3, "concept")
        if "exoplanet" not in exact_types and re.search(
                r"exoplanet|hot jupiter|super[- ]earth|extrasolar", q):
            hits += _search(question, 2, "exoplanet")
        if "comet" not in exact_types and re.search(r"\bcomets?\b", q):
            hits += _search(question, 2, "comet")
        if "asteroid" not in exact_types and re.search(r"\basteroids?\b", q):
            hits += _search(question, 2, "asteroid")
        if re.search(r"\btrojans?\b", q):
            hits += _search(question, 2, "trojan")
        if not docs and not hits:
            hits = _search(question, 3)
        cutoff = min([MAX_DISTANCE] + [h["distance"] + MAX_GAP for h in hits])
        docs += [h for h in hits if h["distance"] <= cutoff]
    except RagUnavailable as exc:
        database, message = False, str(exc)
        docs += [_curated(d) for d in keyword_search(question)]

    unique, seen = [], set()
    for d in docs:
        if d["id"] not in seen:
            seen.add(d["id"])
            unique.append(d)
    return {"documents": unique[:limit], "database": database, "message": message}


# ── STRING INTERFACE (used by older code) ─────────────────────

def _join(docs):
    return "\n\n---\n\n".join(d["text"] for d in docs) if docs else None


def query_rag(user_question, n_results=3):
    """Top matches of any type as one string, or None."""
    if not is_orbital_query(user_question):
        return None
    try:
        return _join(_search(user_question, n_results))
    except RagUnavailable as exc:
        log.warning("%s", exc)
        return None


def query_rag_by_type(user_question, doc_type, n_results=3):
    """Top matches of one type ('planet', 'concept', 'exoplanet', ...), or None."""
    try:
        return _join(_search(user_question, n_results, doc_type))
    except RagUnavailable as exc:
        log.warning("%s", exc)
        return None


def query_rag_multi(user_question):
    """Everything retrieve() finds, as one string, or None."""
    return _join(retrieve(user_question)["documents"])


if __name__ == "__main__":          # exit code 1 if the database cannot be used
    print(status())
    if not status()["ready"]:
        raise SystemExit(1)
    for question in ("What is Mars orbital period and eccentricity?", "How does Hohmann transfer work?",
                     "What is the weather like today?"):
        print(f"\nQ: {question}")
        if not is_orbital_query(question):
            print("   outside the domain")
            continue
        found = retrieve(question)
        if not found["database"]:
            raise SystemExit(found["message"])
        for doc in found["documents"]:
            print(f"   {doc['title']}  [{doc['source']}]  distance={doc.get('distance', 'exact')}")
