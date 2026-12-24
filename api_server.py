"""
Chat-only API server for archive/index_v2.html, the retired chat-focused page.

The primary backend is websocket_server.py, which serves index_rebound.html,
answers the same chat questions (both use chat_service.py) and adds the /ws/sim
simulation stream this file does not have. Kept for that page only;
new work should go through websocket_server.py.
"""
import os
import sys

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import config
from local_access import LocalHostOnly

PORT = 8001     # beside websocket_server.py on 8000

app = FastAPI(title="Astro Thesaurus RAG API")
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS,
                   allow_origin_regex=config.LOCAL_ORIGIN_REGEX,
                   allow_methods=["*"], allow_headers=["*"])
app.add_middleware(LocalHostOnly)       # added last, so it runs first


class ChatRequest(BaseModel):
    message: str


@app.post("/api/chat")
def chat(req: ChatRequest):
    try:
        import chat_service
    except ImportError as exc:
        return {"text": f"⚠️ Part of the installation is missing ({exc}). "
                        "Run: pip install -r requirements.txt, then restart the server.",
                "plot": None, "data": None, "intent": None}
    # This page has no live simulator, so a named planet always gets its plot
    return chat_service.answer(req.message, always_plot_body=True)


@app.get("/api/health")
def health():
    """Health check — returns rebound version and live RAG doc count."""
    import query_rag
    try:
        import rebound
        rebound_ver = rebound.__version__
    except Exception:
        rebound_ver = "not installed"
    return {"status": "online", "rebound": rebound_ver, "model": config.MODEL,
            "rag_docs": query_rag.status()["documents"]}


@app.get("/api/bodies")
async def get_bodies():
    from physics_engine import SOLAR_SYSTEM
    return {"bodies": list(SOLAR_SYSTEM)}


@app.get("/")
async def root():
    return {"status": "Astro Thesaurus API running"}


if __name__ == "__main__":
    import uvicorn
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    print("  ╔══════════════════════════════════════════╗")
    print("  ║   ASTRO THESAURUS — api_server.py        ║")
    print(f"  ║   API: http://localhost:{PORT}              ║")
    print("  ╚══════════════════════════════════════════╝")
    uvicorn.run(app, host=config.HOST, port=PORT, reload=False)
