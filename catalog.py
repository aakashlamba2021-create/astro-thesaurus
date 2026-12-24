"""
Exact lookups in the bundled NASA/JPL datasets.

Vector search is good at concepts and bad at names and numbers, and only 500 of
the ~6100 exoplanets are embedded in ChromaDB. When a question names an object,
its row is read straight from the source file instead. Nothing here is
estimated: a value missing from the dataset is reported as "not listed".
"""
import csv
import functools
import json
import os
import re

import config

EXOPLANET_SOURCE = "NASA Exoplanet Archive (datasets/exoplanets.csv)"
SMALL_BODY_SOURCE = "NASA/JPL Small-Body Database (datasets/{})"

# Asteroid names double as ordinary words and moons (Europa, Hope, Victoria), so
# they are matched only when the question is clearly about asteroids.
_ASTEROID_CONTEXT = re.compile(r"\b(asteroids?|minor planets?|dwarf planets?|main belt|"
                               r"ceres|vesta|pallas|hygiea)\b", re.I)


# Common names -> the name used in the NASA Exoplanet Archive
_ALIASES = {"kepler 90": "koi 351", "51 pegasi": "51 peg", "proxima centauri": "proxima cen",
            "tau ceti": "tau cet", "epsilon eridani": "eps eri", "55 cancri": "55 cnc",
            "beta pictoris": "bet pic"}


def _norm(text):
    text = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    for alias, name in _ALIASES.items():
        text = re.sub(rf"\b{alias}\b", name, text)
    return text


def _contains(haystack, needle):
    return f" {needle} " in f" {haystack} "


@functools.lru_cache(maxsize=1)
def exoplanets():
    """All rows of exoplanets.csv."""
    path = os.path.join(config.DATASETS, "exoplanets.csv")
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(line for line in f if not line.startswith("#")))


# What the archive's mass column holds for a planet, in words. Plain measured masses need none
MASS_NOTES = {
    "minimum": "minimum value, the true mass may be larger",
    "upper limit": "upper limit, the true mass may be smaller",
    "from radius": "estimated from the planet's radius, not measured",
    "unknown": "it is not known whether this is a measured or a minimum mass",
}


@functools.lru_cache(maxsize=1)
def _mass_types():
    path = os.path.join(config.DATASETS, "exoplanet_mass_types.csv")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return {row["pl_name"]: row["mass_type"] for row in csv.DictReader(f)}


def exoplanet_mass_type(row):
    """"mass", a key of MASS_NOTES, or None when no mass is listed."""
    return _mass_types().get(row["pl_name"], "unknown") if number(row, "pl_bmassj") else None


@functools.lru_cache(maxsize=1)
def _exoplanet_index():
    planets, hosts = {}, {}
    for row in exoplanets():
        planets[_norm(row["pl_name"])] = row
        hosts.setdefault(_norm(row["hostname"]), []).append(row)
    return planets, hosts


@functools.lru_cache(maxsize=4)
def _small_bodies(filename):
    with open(os.path.join(config.DATASETS, filename), encoding="utf-8") as f:
        data = json.load(f)
    return [dict(zip(data["fields"], row)) for row in data["data"]
            if len(row) == len(data["fields"])]


def number(row, key):
    """A float from a dataset cell, or None when the cell is blank."""
    try:
        return float(row.get(key) or "")
    except (TypeError, ValueError):
        return None


def find_exoplanet_host(text):
    """Rows for the longest host-star name mentioned in `text`, or []."""
    query, (_, hosts) = _norm(text), _exoplanet_index()
    words = query.split()
    # Try the longest word runs first: "kepler 11" must not match "kepler 1"
    for size in range(min(6, len(words)), 0, -1):
        for i in range(len(words) - size + 1):
            name = " ".join(words[i:i + size])
            if name in hosts and (size > 1 or re.search(r"\d", name)):
                return hosts[name]
    return []


def find_exoplanet(text):
    """The row for a specific planet named in `text` ("TRAPPIST-1 e"), or None."""
    words, (planets, _) = _norm(text).split(), _exoplanet_index()
    for size in range(min(7, len(words)), 1, -1):
        for i in range(len(words) - size + 1):
            row = planets.get(" ".join(words[i:i + size]))
            if row:
                return row
    return None


def _fmt(value, unit=""):
    text = (value or "").strip()
    if not text:
        return "not listed"
    try:
        text = f"{float(text):.6g}"
    except ValueError:
        pass
    return f"{text}{unit}"


def describe_exoplanet(row):
    note = MASS_NOTES.get(exoplanet_mass_type(row))
    return (f"EXOPLANET: {row['pl_name']}\nHost star: {row['hostname']} "
            f"(mass {_fmt(row.get('st_mass'), ' solar masses')})\n"
            f"Semi-major axis: {_fmt(row.get('pl_orbsmax'), ' AU')}\n"
            f"Eccentricity: {_fmt(row.get('pl_orbeccen'))}\n"
            f"Mass: {_fmt(row.get('pl_bmassj'), ' Jupiter masses')}{f' ({note})' if note else ''}\n"
            f"Radius: {_fmt(row.get('pl_rade'), ' Earth radii')}")


def describe_small_body(row, kind):
    lines = [f"{kind}: {row['full_name'].strip()}",
             f"Semi-major axis: {_fmt(row.get('a'), ' AU')}",
             f"Eccentricity: {_fmt(row.get('e'))}",
             f"Inclination: {_fmt(row.get('i'), ' degrees')}",
             f"Orbital period: {_fmt(row.get('per'), ' days')}"]
    return "\n".join(lines)


def _match_small_body(query, filename, kind, limit=2):
    found = []
    for row in _small_bodies(filename):
        full = row["full_name"].strip()
        if kind == "COMET":
            code, _, name = full.partition("/")          # "1P/Halley"
            hit = _contains(query, _norm(full)) or (name and _contains(query, _norm(name)))
        else:
            m = re.match(r"(\d+)\s+([^(]+)", full)        # "1 Ceres (A801 AA)"
            name = _norm(m.group(2)) if m else ""
            hit = len(name) > 2 and not name.isdigit() and _contains(query, name)
        if hit:
            found.append(row)
            if len(found) == limit:
                break
    return found


def lookup(question):
    """
    Facts about objects named in the question.

    Returns a list of {"id", "text", "type", "source"}.
    """
    out, query = [], _norm(question)

    planet = find_exoplanet(question)
    rows = [planet] if planet else find_exoplanet_host(question)[:8]
    for row in rows:
        out.append({"id": f"exoplanet:{row['pl_name']}", "type": "exoplanet",
                    "text": describe_exoplanet(row), "source": EXOPLANET_SOURCE})

    if "comet" in query or "halley" in query or re.search(r"\b\d+p\b", query):
        for row in _match_small_body(query, "comet.json", "COMET"):
            out.append({"id": f"comet:{row['full_name'].strip()}", "type": "comet",
                        "text": describe_small_body(row, "COMET"),
                        "source": SMALL_BODY_SOURCE.format("comet.json")})

    if _ASTEROID_CONTEXT.search(question):
        for row in _match_small_body(query, "asteroids.json", "ASTEROID"):
            out.append({"id": f"asteroid:{row['full_name'].strip()}", "type": "asteroid",
                        "text": describe_small_body(row, "ASTEROID"),
                        "source": SMALL_BODY_SOURCE.format("asteroids.json")})
    return out
