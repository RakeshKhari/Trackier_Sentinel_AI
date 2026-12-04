"""Automation configuration. Targets the LOCAL demo app by default; staging only when explicitly authorized."""
import os

BASE_URL = os.environ.get("QA_BASE_URL", "http://127.0.0.1:5173").rstrip("/")
API_BASE_URL = os.environ.get("QA_API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
STAGING_BASE_URL = os.environ.get("QA_STAGING_BASE_URL", "").rstrip("/")
ARTIFACTS_DIR = os.environ.get("QA_ARTIFACTS_DIR", os.path.join(os.path.dirname(os.path.dirname(__file__)), "artifacts", "local"))
# Local demo credentials only (seeded synthetic users) - override via env for other environments.
QA_USER = os.environ.get("QA_USER", "analyst@demo.sentinel")
QA_PASSWORD = os.environ.get("QA_PASSWORD", "Analyst@123")
