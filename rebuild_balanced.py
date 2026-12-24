"""
Build the ChromaDB collection used by the chatbot. Run once after installing,
and again after changing knowledge_base.py or the datasets:

    python rebuild_balanced.py

The new collection is built next to the old one and swapped in at the end, so a
failure half-way leaves the existing database untouched.
"""
import argparse
import json
import os
import sys

import catalog
import config
from knowledge_base import CONCEPTS, CURATED_SOURCE, title

EXOPLANET_LIMIT = 500      # any planet can still be found by name, see catalog.py
SMALL_BODY_LIMIT = 100
BATCH = 200


def load_small_bodies(filename, limit=None):
    with open(os.path.join(config.DATASETS, filename), encoding="utf-8") as f:
        data = json.load(f)
    rows = [dict(zip(data["fields"], r)) for r in data["data"] if len(r) == len(data["fields"])]
    return rows[:limit]


def collect_documents(exoplanets=EXOPLANET_LIMIT):
    """All documents as (id, text, metadata) tuples."""
    docs = [(cid, text, {"source": CURATED_SOURCE, "type": kind, "title": title(text)})
            for cid, text, kind in CONCEPTS]

    rows = [r for r in catalog.exoplanets() if (r.get("pl_orbsmax") or "").strip()]
    for i, row in enumerate(rows[:exoplanets]):
        docs.append((f"exo_{i}", catalog.describe_exoplanet(row),
                     {"source": catalog.EXOPLANET_SOURCE, "type": "exoplanet",
                      "title": row["pl_name"]}))

    for prefix, filename, kind, limit in (
            ("ast", "asteroids.json", "asteroid", SMALL_BODY_LIMIT),
            ("tj", "trojan.json", "trojan", SMALL_BODY_LIMIT),
            ("cm", "comet.json", "comet", None)):
        label = "JUPITER TROJAN" if kind == "trojan" else kind.upper()
        for i, row in enumerate(load_small_bodies(filename, limit)):
            text = catalog.describe_small_body(row, label)
            if kind == "trojan":
                text += "\nCo-orbits with Jupiter near its L4 or L5 Lagrange point"
            docs.append((f"{prefix}_{i}", text,
                         {"source": catalog.SMALL_BODY_SOURCE.format(filename), "type": kind,
                          "title": row["full_name"].strip()}))
    return docs


def build(path=None, exoplanets=EXOPLANET_LIMIT, log=print):
    """Build the collection and return the number of documents."""
    import chromadb
    docs = collect_documents(exoplanets)
    client = chromadb.PersistentClient(path=path or config.CHROMA_PATH)
    staging = f"{config.COLLECTION}_building"
    existing = {c.name for c in client.list_collections()}
    if staging in existing:                      # left over from an interrupted run
        client.delete_collection(staging)
    collection = client.create_collection(staging)
    for i in range(0, len(docs), BATCH):
        ids, texts, metas = zip(*docs[i:i + BATCH])
        collection.add(ids=list(ids), documents=list(texts), metadatas=list(metas))
        log(f"  embedded {min(i + BATCH, len(docs))}/{len(docs)}")
    if config.COLLECTION in existing:
        client.delete_collection(config.COLLECTION)
    collection.modify(name=config.COLLECTION)
    return collection.count()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build the chatbot's ChromaDB database")
    parser.add_argument("--exoplanets", type=int, default=EXOPLANET_LIMIT,
                        help=f"how many exoplanets to embed (default {EXOPLANET_LIMIT})")
    args = parser.parse_args()
    print("Building the knowledge database (the first run downloads a small embedding model)...")
    try:
        total = build(exoplanets=args.exoplanets)
    except Exception as exc:
        sys.exit(f"Build failed, any existing database was kept: {exc}")
    print(f"Done: {total} documents in {config.CHROMA_PATH}")
