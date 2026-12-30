"""The viewer is only reachable with a viewer session for THAT study."""
import pytest
from fastapi.testclient import TestClient

from app import orthanc
from app.config import settings
from app.main import app
from app.routers.viewer import path_allowed
from app.security import create_viewer_token
from tests.helpers import login, real_dicom_files

UID = "1.2.3"


@pytest.fixture
def viewer_on(monkeypatch):
    """Switch Orthanc on, with a fake upload that returns a fixed study UID."""
    monkeypatch.setattr(settings, "orthanc_url", "http://orthanc:8042")
    monkeypatch.setattr(orthanc, "push_study", lambda d: {
        "orthanc_id": "abc", "study_uid": UID, "viewer_path": f"/ohif/viewer?StudyInstanceUIDs={UID}"})


def upload_done(c, h):
    r = c.post("/studies", headers=h, data={"task": "liver_ct"}, files=real_dicom_files(2))
    assert r.status_code == 201
    return r.json()["study_id"]


def check(c, uri):
    return c.get("/viewer-check", headers={"X-Forwarded-Uri": uri})


@pytest.mark.parametrize("uri", [
    "/ohif/viewer?StudyInstanceUIDs=1.2.3", "/ohif/app-config.js",
    "/dicom-web/studies/1.2.3", "/dicom-web/studies/1.2.3/metadata",
    "/dicom-web/studies/1.2.3/series/4.5/instances/6.7/frames/1",
    "/dicom-web/studies?StudyInstanceUID=1.2.3",
])
def test_allowed_addresses(uri):
    assert path_allowed(uri, UID)


@pytest.mark.parametrize("uri", [
    "", "/", "/studies", "/patients", "/instances/abc/file", "/system", "/ui/app/",
    "/dicom-web/studies", "/dicom-web/studies?StudyInstanceUID=9.9",
    "/dicom-web/studies/1.2.30/metadata", "/dicom-web/studies/9.9/metadata",
    "/ohif/../studies", "/dicom-web/studies/1.2.3/../../../patients",
    "/ohif/%2e%2e/studies", "//ohif/x", "/ohifx/x",
])
def test_refused_addresses(uri):
    assert not path_allowed(uri, UID)


def test_no_session_means_401():
    with TestClient(app) as c:
        assert check(c, "/ohif/viewer").status_code == 401


def test_a_session_opens_only_its_own_study(viewer_on):
    with TestClient(app) as c:
        h = login(c)
        sid = upload_done(c, h)
        r = c.post(f"/studies/{sid}/viewer-session", headers=h)
        assert r.status_code == 200
        assert r.json()["url"].endswith(f"/ohif/viewer?StudyInstanceUIDs={UID}")
        assert "HttpOnly" in r.headers["set-cookie"]       # not readable by page scripts
        # The cookie is now in the client: the viewer and its own study pass...
        assert check(c, f"/ohif/viewer?StudyInstanceUIDs={UID}").status_code == 200
        assert check(c, f"/dicom-web/studies/{UID}/metadata").status_code == 200
        # ...but not the list of studies, other studies, or Orthanc's own pages.
        assert check(c, "/dicom-web/studies").status_code == 403
        assert check(c, "/dicom-web/studies/9.9/metadata").status_code == 403
        assert check(c, "/studies").status_code == 403


def test_an_expired_session_is_refused():
    with TestClient(app) as c:
        c.cookies.set(settings.viewer_cookie_name, create_viewer_token(UID, 1, minutes=-1))
        assert check(c, "/ohif/viewer").status_code == 401


def test_a_login_token_is_not_a_viewer_session():
    from app.security import create_token
    with TestClient(app) as c:
        c.cookies.set(settings.viewer_cookie_name, create_token(1, "admin"))
        assert check(c, "/ohif/viewer").status_code == 401


def test_a_forged_session_is_refused():
    import jwt
    forged = jwt.encode({"scope": "viewer", "uid": UID, "sub": "1"}, "not-the-real-key", "HS256")
    with TestClient(app) as c:
        c.cookies.set(settings.viewer_cookie_name, forged)
        assert check(c, "/ohif/viewer").status_code == 401


def test_a_study_without_viewer_gets_no_session():
    with TestClient(app) as c:      # Orthanc is off: the study has no viewer link
        h = login(c)
        sid = upload_done(c, h)
        assert c.post(f"/studies/{sid}/viewer-session", headers=h).status_code == 409


def test_another_doctor_cannot_open_the_viewer_of_someone_elses_study(viewer_on):
    with TestClient(app) as c:
        admin = login(c)
        sid = upload_done(c, admin)
        made = c.post("/auth/users", headers=admin,
                      json={"username": "dr_other", "password": "pw-other-1", "role": "doctor"})
        assert made.status_code in (201, 409)
        other = login(c, "dr_other", "pw-other-1")
        assert c.post(f"/studies/{sid}/viewer-session", headers=other).status_code == 404
