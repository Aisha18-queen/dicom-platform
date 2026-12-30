"""Contract test: the backend must accept the sample files written by the ML teammate
(worker/samples/) exactly as they are, and return them through the result endpoint."""
import json
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models import KeyTable, Study, User
from tests.helpers import login

SAMPLES = Path(__file__).resolve().parents[2] / "worker" / "samples"

CASES = [
    ("fake_mri_success.json", "done"),
    ("fake_mri_low_confidence.json", "done"),
    ("fake_ct_success.json", "done"),
    ("fake_error.json", "failed"),
]


def make_study(task):
    """A study waiting for its result (created directly, without an upload)."""
    with SessionLocal() as db:
        admin = db.query(User).filter_by(username="admin").first()
        study_id, key = str(uuid.uuid4()), uuid.uuid4().hex
        db.add(Study(id=study_id, owner_id=admin.id, task=task, status="queued", file_count=1))
        db.flush()
        db.add(KeyTable(study_id=study_id, random_key=key, patient_id="p", patient_name="n"))
        db.commit()
    return study_id, key


@pytest.mark.parametrize("filename,expected_status", CASES)
def test_the_sample_files_are_accepted_and_returned(filename, expected_status):
    sample = json.loads((SAMPLES / filename).read_text(encoding="utf-8"))
    with TestClient(app) as c:
        h = login(c)
        study_id, key = make_study(sample["task"])
        sample["key"] = key   # the real job key replaces the example one
        r = c.post("/internal/results", headers={"X-Worker-Secret": settings.worker_secret}, json=sample)
        assert r.status_code == 200, r.text

        res = c.get(f"/studies/{study_id}/result", headers=h).json()
        assert res["status"] == expected_status
        assert res["disclaimer"] == sample["disclaimer"]
        if expected_status == "done":
            assert res["result"] == sample["result"]
        else:
            assert res["error"]["code"] == sample["error"]["code"]
