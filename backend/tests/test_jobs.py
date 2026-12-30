"""Tests for the job queue: statuses, results, the worker callback and the queue modes."""
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app import jobs
from app.config import settings
from app.dummy_workers import dummy_brain_mri, dummy_liver_ct
from app.main import app
from tests.helpers import key_of, login, real_dicom_files

LIVER = {"task": "liver_ct"}


def worker_headers():
    return {"X-Worker-Secret": settings.worker_secret}


def success_payload(key, task="liver_ct"):
    return {"key": key, "task": task, "status": "success",
            "model": {"name": "test", "version": "1"},
            "result": {"detection": {"tumor_detected": False}},
            "disclaimer": "Research use only, not for clinical diagnosis"}


def upload(c, h, monkeypatch=None, mode=None):
    if mode:
        monkeypatch.setattr(settings, "queue_mode", mode)
    r = c.post("/studies", headers=h, data=LIVER, files=real_dicom_files(2))
    assert r.status_code == 201
    return r.json()


def test_local_queue_runs_the_dummy_worker_to_the_end():
    with TestClient(app) as c:
        h = login(c)
        body = upload(c, h)
        assert body["status"] == "queued"

        study = c.get(f"/studies/{body['study_id']}", headers=h).json()
        assert study["status"] == "done"          # the dummy worker has finished

        res = c.get(f"/studies/{body['study_id']}/result", headers=h).json()
        assert res["status"] == "done" and res["task"] == "liver_ct"
        assert res["dummy"] is True                # fake results are always labelled
        assert res["result"]["lesion_count"] == 2
        assert res["disclaimer"].startswith("Research use only")
        assert "key" not in res                    # the random key is never shown to the frontend

        # The anonymized copy was removed from the hand-over area.
        assert not (Path(settings.transfer_dir) / key_of(body["study_id"]) / "input").exists()


def test_result_is_empty_while_the_queue_is_off(monkeypatch):
    with TestClient(app) as c:
        h = login(c)
        body = upload(c, h, monkeypatch, "off")
        assert body["status"] == "anonymized"
        res = c.get(f"/studies/{body['study_id']}/result", headers=h).json()
        assert res["status"] == "anonymized" and res["result"] is None and res["error"] is None


def test_worker_callback_stores_the_result(monkeypatch):
    with TestClient(app) as c:
        h = login(c)
        body = upload(c, h, monkeypatch, "off")
        key = key_of(body["study_id"])

        r = c.post("/internal/results", headers=worker_headers(), json=success_payload(key))
        assert r.status_code == 200 and r.json()["status"] == "done"

        res = c.get(f"/studies/{body['study_id']}/result", headers=h).json()
        assert res["status"] == "done"
        assert res["result"]["detection"]["tumor_detected"] is False

        # A second answer for the same job is refused.
        again = c.post("/internal/results", headers=worker_headers(), json=success_payload(key))
        assert again.status_code == 409


def test_worker_callback_needs_the_secret():
    with TestClient(app) as c:
        payload = success_payload("0" * 32)
        assert c.post("/internal/results", json=payload).status_code == 403
        wrong = c.post("/internal/results", headers={"X-Worker-Secret": "nope"}, json=payload)
        assert wrong.status_code == 403


def test_worker_error_marks_the_study_as_failed(monkeypatch):
    with TestClient(app) as c:
        h = login(c)
        body = upload(c, h, monkeypatch, "off")
        payload = {"key": key_of(body["study_id"]), "task": "liver_ct", "status": "error",
                   "error": {"code": "NO_LIVER_DETECTED", "message": "No liver found."}}
        assert c.post("/internal/results", headers=worker_headers(), json=payload).status_code == 200
        res = c.get(f"/studies/{body['study_id']}/result", headers=h).json()
        assert res["status"] == "failed"
        assert res["error"]["code"] == "NO_LIVER_DETECTED"
        assert res["result"] is None


def test_callback_rejects_a_result_for_another_task(monkeypatch):
    with TestClient(app) as c:
        h = login(c)
        body = upload(c, h, monkeypatch, "off")
        payload = success_payload(key_of(body["study_id"]), task="brain_mri")
        assert c.post("/internal/results", headers=worker_headers(), json=payload).status_code == 422


def test_callback_rejects_an_unknown_key():
    with TestClient(app) as c:
        r = c.post("/internal/results", headers=worker_headers(), json=success_payload("f" * 32))
        assert r.status_code == 404


def test_dummy_workers_have_the_agreed_shape(tmp_path):
    for i in range(3):
        (tmp_path / f"{i}.dcm").write_bytes(b"x")
    key = "a" * 32

    mri = dummy_brain_mri(tmp_path, key)
    assert mri["key"] == key and mri["task"] == "brain_mri" and mri["status"] == "success"
    assert mri["dummy"] is True
    assert abs(sum(mri["result"]["probabilities"].values()) - 1.0) < 1e-9
    assert mri["result"]["slices_used"] == 3
    assert mri["disclaimer"].startswith("Research use only")

    ct = dummy_liver_ct(tmp_path, tmp_path, key)
    assert ct["key"] == key and ct["task"] == "liver_ct" and ct["status"] == "success"
    for field in ("liver_volume_ml", "tumor_volume_ml", "lesion_count", "seg_file",
                  "seg_study_uid", "seg_series_uid", "segments"):
        assert field in ct["result"]


def test_celery_mode_sends_the_job_to_the_queue_of_its_task(monkeypatch):
    sent = []
    fake_celery = SimpleNamespace(send_task=lambda name, args=None, queue=None, **kw: sent.append((name, args, queue)))
    monkeypatch.setattr(jobs, "_celery", lambda: fake_celery)
    with TestClient(app) as c:
        h = login(c)
        body = upload(c, h, monkeypatch, "celery")
        key = key_of(body["study_id"])
        assert body["status"] == "queued"
        assert sent == [("worker.run_job", [key, "liver_ct"], "liver_ct")]
        # The anonymized study was copied to the hand-over area, in a folder named by the key.
        assert len(list((Path(settings.transfer_dir) / key / "input").iterdir())) == 2


def test_queue_failure_marks_the_study_as_failed(monkeypatch):
    def broken():
        raise RuntimeError("Redis is down")
    monkeypatch.setattr(jobs, "_celery", broken)
    with TestClient(app) as c:
        h = login(c)
        body = upload(c, h, monkeypatch, "celery")
        assert body["status"] == "failed"
        res = c.get(f"/studies/{body['study_id']}/result", headers=h).json()
        assert res["error"]["code"] == "QUEUE_UNAVAILABLE"


# ---- robustness: timeout, retry, cleanup -------------------------------------------------

def fake_queue(monkeypatch):
    """Replace Celery with a recorder, so jobs stay 'queued' and we can see how they were sent."""
    sent = []
    fake = SimpleNamespace(send_task=lambda name, args=None, queue=None, **kw: sent.append((name, args, queue, kw)))
    monkeypatch.setattr(jobs, "_celery", lambda: fake)
    return sent


def make_old(study_id, hours=2):
    """Pretend the study was created some hours ago."""
    from datetime import datetime, timedelta, timezone
    from app.database import SessionLocal
    from app.models import Study
    with SessionLocal() as db:
        db.get(Study, study_id).created_at = datetime.now(timezone.utc) - timedelta(hours=hours)
        db.commit()


def test_celery_jobs_get_a_time_limit(monkeypatch):
    sent = fake_queue(monkeypatch)
    with TestClient(app) as c:
        h = login(c)
        upload(c, h, monkeypatch, "celery")
        kwargs = sent[0][3]
        assert kwargs["time_limit"] == settings.job_timeout_minutes * 60
        assert kwargs["expires"] == settings.job_timeout_minutes * 60


def test_a_stuck_job_times_out_and_can_be_retried(monkeypatch):
    sent = fake_queue(monkeypatch)
    with TestClient(app) as c:
        h = login(c)
        body = upload(c, h, monkeypatch, "celery")
        sid = body["study_id"]
        assert c.get(f"/studies/{sid}", headers=h).json()["status"] == "queued"

        make_old(sid)  # the worker never answered
        res = c.get(f"/studies/{sid}/result", headers=h).json()
        assert res["status"] == "failed" and res["error"]["code"] == "JOB_TIMEOUT"

        # A late answer from the dead job is refused (the study is already final).
        late = c.post("/internal/results", headers=worker_headers(), json=success_payload(key_of(sid)))
        assert late.status_code == 409

        # Retry sends it to the queue again.
        r = c.post(f"/studies/{sid}/retry", headers=h)
        assert r.status_code == 200 and r.json()["status"] == "queued"
        assert len(sent) == 2 and sent[1][1] == [key_of(sid), "liver_ct"]
        again = c.get(f"/studies/{sid}/result", headers=h).json()
        assert again["status"] == "queued" and again["error"] is None


def test_retry_is_refused_when_the_model_rejected_the_study(monkeypatch):
    with TestClient(app) as c:
        h = login(c)
        body = upload(c, h, monkeypatch, "off")
        payload = {"key": key_of(body["study_id"]), "task": "liver_ct", "status": "error",
                   "error": {"code": "NO_LIVER_FOUND", "message": "No liver."}}
        c.post("/internal/results", headers=worker_headers(), json=payload)
        r = c.post(f"/studies/{body['study_id']}/retry", headers=h)
        assert r.status_code == 409


def test_retry_after_a_queue_failure(monkeypatch):
    def broken():
        raise RuntimeError("Redis is down")
    monkeypatch.setattr(jobs, "_celery", broken)
    with TestClient(app) as c:
        h = login(c)
        body = upload(c, h, monkeypatch, "celery")
        assert body["status"] == "failed"
        sent = fake_queue(monkeypatch)  # Redis is back
        r = c.post(f"/studies/{body['study_id']}/retry", headers=h)
        assert r.json()["status"] == "queued" and len(sent) == 1


def test_a_database_failure_after_anonymizing_leaves_no_files(monkeypatch):
    from app.routers import studies as studies_router
    before = set(Path(settings.upload_dir).iterdir())

    def broken_key_table(**kwargs):
        raise RuntimeError("database down")
    monkeypatch.setattr(studies_router, "KeyTable", broken_key_table)

    with TestClient(app) as c:
        h = login(c)
        r = c.post("/studies", headers=h, data=LIVER, files=real_dicom_files(2))
        assert r.status_code == 500
    assert set(Path(settings.upload_dir).iterdir()) == before  # nothing orphaned on disk


# ---- Orthanc / viewer ---------------------------------------------------------------------

def test_the_study_is_sent_to_the_viewer_when_orthanc_is_on(monkeypatch):
    from app import orthanc
    calls = []

    def fake_push(anon_dir):
        calls.append(anon_dir)
        return {"orthanc_id": "abc", "study_uid": "1.2.3",
                "viewer_path": "/ohif/viewer?StudyInstanceUIDs=1.2.3"}
    monkeypatch.setattr(settings, "orthanc_url", "http://orthanc:8042")
    monkeypatch.setattr(orthanc, "push_study", fake_push)
    with TestClient(app) as c:
        h = login(c)
        body = upload(c, h)  # local mode: the dummy worker finishes at once
        res = c.get(f"/studies/{body['study_id']}/result", headers=h).json()
        assert res["status"] == "done"
        assert res["viewer"]["study_uid"] == "1.2.3"
        assert res["viewer"]["url"].endswith("/ohif/viewer?StudyInstanceUIDs=1.2.3")
        assert len(calls) == 1 and calls[0].name == "anonymized"  # only the anonymized copy


def test_no_viewer_link_when_orthanc_is_off():
    with TestClient(app) as c:
        h = login(c)
        body = upload(c, h)
        res = c.get(f"/studies/{body['study_id']}/result", headers=h).json()
        assert res["status"] == "done" and res["viewer"] is None


def test_an_orthanc_failure_does_not_fail_the_analysis(monkeypatch):
    from app import orthanc

    def broken(anon_dir):
        raise RuntimeError("Orthanc is down")
    monkeypatch.setattr(settings, "orthanc_url", "http://orthanc:8042")
    monkeypatch.setattr(orthanc, "push_study", broken)
    with TestClient(app) as c:
        h = login(c)
        body = upload(c, h)
        res = c.get(f"/studies/{body['study_id']}/result", headers=h).json()
        assert res["status"] == "done" and res["viewer"] is None


def test_orthanc_client_uploads_every_file_and_reads_the_study_uid(monkeypatch, tmp_path):
    import httpx
    from app import orthanc
    for i in range(3):
        (tmp_path / f"{i}.dcm").write_bytes(b"x")
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        if request.method == "POST":
            return httpx.Response(200, json={"ID": "inst", "ParentStudy": "S1"})
        return httpx.Response(200, json={"MainDicomTags": {"StudyInstanceUID": "9.8.7"}})
    monkeypatch.setattr(orthanc, "_client",
                        lambda: httpx.Client(transport=httpx.MockTransport(handler), base_url="http://orthanc"))

    info = orthanc.push_study(tmp_path)
    assert info == {"orthanc_id": "S1", "study_uid": "9.8.7",
                    "viewer_path": "/ohif/viewer?StudyInstanceUIDs=9.8.7"}
    assert seen.count(("POST", "/instances")) == 3 and ("GET", "/studies/S1") in seen


def test_orthanc_client_refuses_files_from_two_studies(monkeypatch, tmp_path):
    import httpx
    import pytest
    from app import orthanc
    for i in range(2):
        (tmp_path / f"{i}.dcm").write_bytes(b"x")
    parents = iter(["S1", "S2"])
    monkeypatch.setattr(orthanc, "_client", lambda: httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"ParentStudy": next(parents)})),
        base_url="http://orthanc"))
    with pytest.raises(ValueError):
        orthanc.push_study(tmp_path)
