#!/usr/bin/env python
"""Reset the database and re-seed deterministic synthetic demo data (also regenerates demo_data/*.csv).

Usage:  .venv/bin/python scripts/seed.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.database.seed import reset_and_seed  # noqa: E402

if __name__ == "__main__":
    counts = reset_and_seed(export=True)
    print("Seeded synthetic data:", counts)
    print("CSV exports written to demo_data/")
