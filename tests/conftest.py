import os
import sys

# The name Starlette's TestClient uses; every other foreign name must be refused
os.environ.setdefault("ASTRO_ALLOWED_HOSTS", "testserver")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
