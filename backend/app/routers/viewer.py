"""Access to the viewer (Orthanc + OHIF) for logged-in doctors only.

The browser never talks to Orthanc directly. It goes through Caddy, and before EVERY request
Caddy asks this backend (GET /viewer-check) whether the request may pass:

  1. the doctor logs in to the platform and asks for a viewer session for ONE study
     (POST /studies/{id}/viewer-session): the backend checks the study is theirs and sets
     a short-lived cookie that names that study;
  2. Caddy forwards the cookie and the requested address to /viewer-check, which answers
     200 (pass), 401 (no or expired session) or 403 (this address is not allowed);
  3. only after a 200 does Caddy pass the request on to Orthanc.
"""
import json
import logging
from urllib.parse import parse_qs, unquote, urlsplit

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from .. import audit
from ..config import settings
from ..database import get_db
from ..deps import require_role
from ..models import User
from ..security import create_viewer_token, decode_viewer_token
from .studies import _owned_study

log = logging.getLogger(__name__)
router = APIRouter(tags=["viewer"])


def path_allowed(uri: str, study_uid: str) -> bool:
    """May a viewer session for `study_uid` request this address from Orthanc?

    Allowed: the OHIF web app itself (static files), and the DICOMweb data of THAT study only.
    Everything else (the list of all studies, patients, the Orthanc admin pages, other
    studies) is refused, because Orthanc itself would serve any of it.
    """
    parts = urlsplit(uri)
    path = unquote(parts.path)
    # No path tricks: parent folders, doubled slashes, backslashes, left-over % escapes.
    if ".." in path or "//" in path or "\\" in path or "%" in path or "\x00" in path:
        return False
    if path == "/ohif" or path.startswith("/ohif/"):
        return True
    prefix = f"/dicom-web/studies/{study_uid}"
    if path == prefix or path.startswith(prefix + "/"):
        return True
    if path == "/dicom-web/studies":  # a search is fine only when it asks for THIS study
        wanted = parse_qs(parts.query).get("StudyInstanceUID", [])
        return wanted == [study_uid]
    return False


@router.post("/studies/{study_id}/viewer-session")
def open_viewer(
    study_id: str,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("doctor", "admin")),
):
    """Give the doctor's browser access to the viewer for this one study."""
    study = _owned_study(db, study_id, user)
    viewer = (json.loads(study.result_json) if study.result_json else {}).get("viewer")
    if not viewer:
        raise HTTPException(409, "This study is not in the viewer (yet)")
    response.set_cookie(
        settings.viewer_cookie_name,
        create_viewer_token(viewer["study_uid"], user.id),
        max_age=settings.viewer_token_minutes * 60,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    audit.log(db, user.id, "viewer", study_id)
    return {"url": viewer["url"], "expires_in_minutes": settings.viewer_token_minutes}


@router.get("/viewer-check", include_in_schema=False)
def viewer_check(request: Request):
    """Called by Caddy before every request to the viewer. Returns no data, only 200/401/403."""
    try:
        claims = decode_viewer_token(request.cookies.get(settings.viewer_cookie_name, ""))
    except jwt.PyJWTError:
        raise HTTPException(401, "No viewer session, or it has expired")
    uri = request.headers.get("x-forwarded-uri", "")
    if not path_allowed(uri, claims["uid"]):
        log.warning("Viewer request refused: %s", urlsplit(uri).path)  # a path, never patient data
        raise HTTPException(403, "This address is not allowed for this session")
    return Response(status_code=200)
