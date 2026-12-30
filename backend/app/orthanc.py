"""Send an ANONYMIZED study to Orthanc (clinical zone) and build the viewer link.

Only anonymized files ever go here. The key table (real identity) never leaves the database.
If Orthanc is down the analysis result is still saved: the viewer link is simply missing.
"""
from pathlib import Path

import httpx

from .config import settings


def enabled() -> bool:
    return bool(settings.orthanc_url)


def _client() -> httpx.Client:
    return httpx.Client(
        base_url=settings.orthanc_url,
        auth=(settings.orthanc_user, settings.orthanc_password),
        timeout=60,
    )


def push_study(anon_dir: Path) -> dict:
    """Upload every .dcm of the anonymized folder. Returns the study's Orthanc id and UID,
    plus the path of the OHIF viewer page for it."""
    files = sorted(anon_dir.glob("*.dcm"))
    if not files:
        raise ValueError("No anonymized files to send to Orthanc")
    study_ids = set()
    with _client() as client:
        for f in files:
            r = client.post("/instances", content=f.read_bytes(),
                            headers={"Content-Type": "application/dicom"})
            r.raise_for_status()
            study_ids.add(r.json()["ParentStudy"])
        if len(study_ids) != 1:
            raise ValueError("The anonymized files belong to more than one study")
        orthanc_id = study_ids.pop()
        info = client.get(f"/studies/{orthanc_id}")
        info.raise_for_status()
        study_uid = info.json()["MainDicomTags"]["StudyInstanceUID"]
    return {
        "orthanc_id": orthanc_id,
        "study_uid": study_uid,
        "viewer_path": f"/ohif/viewer?StudyInstanceUIDs={study_uid}",
    }
