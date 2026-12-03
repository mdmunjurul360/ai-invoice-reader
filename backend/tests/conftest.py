"""Test setup: point the app at a throwaway DB + upload folder BEFORE importing it."""

import os
import sys
import tempfile

_tmp = tempfile.mkdtemp(prefix="docintel-test-")
os.environ["DB_PATH"] = os.path.join(_tmp, "test.db")
os.environ["UPLOAD_DIR"] = os.path.join(_tmp, "uploads")
os.makedirs(os.environ["UPLOAD_DIR"], exist_ok=True)

# Make `app` importable when pytest runs from backend/
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# TestClient does not run startup events unless used as a context manager,
# so create the tables explicitly here.
from app import db as _db  # noqa: E402

_db.init_db()

SAMPLE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "sample_invoices",
)
