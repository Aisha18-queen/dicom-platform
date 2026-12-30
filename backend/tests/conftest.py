"""Runs before any test module: every test run gets a fresh database and fresh folders,
and the dummy worker runs locally without delay (no Redis needed)."""
import os
import tempfile
from pathlib import Path

os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp(), 'test.db').as_posix()}"
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp()
os.environ["TRANSFER_DIR"] = tempfile.mkdtemp()
os.environ["QUEUE_MODE"] = "local"
os.environ["DUMMY_DELAY_SECONDS"] = "0"
os.environ["WORKER_SECRET"] = "test-secret"
# Fixed test values, so a developer's own .env or shell variables can never change the tests.
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "admin"
os.environ["SECRET_KEY"] = "test-only-secret-key-at-least-32-bytes-long"
os.environ["JOB_TIMEOUT_MINUTES"] = "30"
os.environ["ORTHANC_URL"] = ""   # no Orthanc in tests, unless a test switches it on
