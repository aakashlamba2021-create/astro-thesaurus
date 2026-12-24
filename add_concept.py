"""
Add or update documents in the existing ChromaDB collection without a rebuild.

    python add_concept.py                       # sync all curated notes
    python add_concept.py my_id "CONCEPT: ..."  # add or replace one note

Notes added on the command line are lost at the next rebuild. To keep one, add
it to CONCEPTS in knowledge_base.py instead.
"""
import sys

import query_rag
from knowledge_base import CONCEPTS, CURATED_SOURCE, title


def upsert(entries):
    """entries: iterable of (id, text, type). Returns the collection size."""
    entries = list(entries)
    collection = query_rag.get_collection()
    collection.upsert(
        ids=[cid for cid, _, _ in entries],
        documents=[text for _, text, _ in entries],
        metadatas=[{"source": CURATED_SOURCE, "type": kind, "title": title(text)}
                   for _, text, kind in entries])
    return collection.count()


if __name__ == "__main__":
    if len(sys.argv) not in (1, 3):
        sys.exit(__doc__)
    new = CONCEPTS if len(sys.argv) == 1 else [(sys.argv[1], sys.argv[2], "concept")]
    try:
        total = upsert(new)
    except query_rag.RagUnavailable as exc:
        sys.exit(str(exc))
    print(f"Added or updated {len(new)} document(s). Total now: {total}")
