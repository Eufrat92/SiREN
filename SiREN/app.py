"""Vercel entrypoint: exposes the FastAPI instance from backend/siren/main.py."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))

from siren.main import app  # noqa: E402

__all__ = ["app"]
