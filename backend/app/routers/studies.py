import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from .. import audit, results
from ..anonymizer import anonymize_folder
from ..config import settings
from ..database import get_db
from ..deps import get_current_user, require_role
from ..jobs import dispatch
from ..models import KeyTable, Study, User
from ..routing import TASKS, check_task, detect_task, read_study_info
from ..upload_validation import check_all_dicom, extract_zip, save_upload

router = APIRouter(prefix="/studies", tags=["studies"])


async def _receive(files: list[UploadFile], study_dir: Path, raw_dir: Path) -> None:
    """Save the uploaded files into raw_dir and validate them
    (type, size, count, DICOM signature). Used by upload and detect."""
    if not files:
        raise HTTPException(400, "No files received")
    if len(files) > settings.max_files:
        raise HTTPException(413, f"Too many files (max {settings.max_files})")
    n = 0
    for f in files:
        name = (f.filename or "").lower()
        if name.endswith(".zip"):
            tmp = study_dir / "tmp.zip"
            await save_upload(f, tmp)
            n += extract_zip(tmp, raw_dir, n)
            tmp.unlink()
        elif name.endswith(".dcm"):
            n += 1
            await save_upload(f, raw_dir / f"{n:06d}.dcm")
        else:
            raise HTTPException(400, "Only .dcm files or a .zip are accepted")
    check_all_dicom(raw_dir)


def _start_job(db: Session, study_id: str, task: str, key: str, anon_dir: Path,
               background_tasks: BackgroundTasks) -> str:
    """Hand the anonymized study to the queue. Never raises: a queue problem becomes a
    "failed" study with the error code QUEUE_UNAVAILABLE (which can be retried)."""
    status = "anonymized"
    try:
        status = dispatch(task, key, anon_dir, background_tasks)
        if status != "anonymized":
            db.get(Study, study_id).status = status
            db.commit()
    except Exception:
        db.rollback()
        study = db.get(Study, study_id)
        study.status = "failed"
        study.error_code = "QUEUE_UNAVAILABLE"
        study.error_message = "The analysis could not be started. Please try again later."
        db.commit()
        status = "failed"
    return status


@router.post("/detect")
async def detect_study_task(
    files: list[UploadFile] = File(...),
    user: User = Depends(require_role("doctor", "admin")),
):
    """Suggest Brain MRI or Liver CT so the upload form can pre-fill its selector.
    The files are examined and then deleted immediately; nothing is stored."""
    tmp_dir = Path(settings.upload_dir) / f"_detect_{uuid.uuid4()}"
    raw_dir = tmp_dir / "raw"
    raw_dir.mkdir(parents=True)
    try:
        await _receive(files, tmp_dir, raw_dir)
        info = read_study_info(raw_dir)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    task, confidence = detect_task(info)
    return {
        "suggested_task": task,
        "confidence": confidence,
        "modality": ", ".join(sorted(info.modalities)),
        "body_part": ", ".join(sorted(info.body_parts)),
        "sequence": info.sequence,
        "t1_status": info.t1_status,   # MRI only: "t1", "not_t1", "unknown" (empty for other modalities)
        "series_count": info.series_count,
        "file_count": info.file_count,
    }


@router.get("/tasks")
def list_tasks(_: User = Depends(get_current_user)):
    """The options for the task selector."""
    return [{"id": task_id, "label": spec["label"]} for task_id, spec in TASKS.items()]


@router.post("", status_code=201)
async def upload_study(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    task: str = Form(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_role("doctor", "admin")),
):
    study_id = str(uuid.uuid4())
    study_dir = Path(settings.upload_dir) / study_id
    raw_dir = study_dir / "raw"
    anon_dir = study_dir / "anonymized"
    raw_dir.mkdir(parents=True)
    try:
        # 1. Receive and validate (type, size, count, DICOM signature)
        await _receive(files, study_dir, raw_dir)

        # 2. Check the doctor's task against the DICOM metadata (before anonymizing)
        routing_warnings = check_task(task, read_study_info(raw_dir))

        # 3. Anonymize. Originals are deleted as soon as this succeeds.
        try:
            result = anonymize_folder(raw_dir, anon_dir, delete_originals=True)
        except Exception:
            # Don't include the error text: it could contain patient data.
            raise HTTPException(422, "The study could not be anonymized (is it a valid DICOM study?)")
    except Exception:
        shutil.rmtree(study_dir, ignore_errors=True)  # never keep a half-processed upload
        raise

    # 4. Save the study and the pseudonymization link (key <-> patient)
    try:
        db.add(Study(id=study_id, owner_id=user.id, file_count=result.file_count,
                     task=task, status="anonymized"))
        db.flush()  # make sure the study row exists before the key table row refers to it
        db.add(KeyTable(
            study_id=study_id,
            random_key=result.study_key,
            patient_id=result.patient_id,
            patient_name=result.patient_name,
        ))
        db.commit()
    except Exception:
        # The originals are already deleted and the key was not saved, so the anonymized
        # files could never be linked to a patient. Remove them rather than leave orphans.
        db.rollback()
        shutil.rmtree(study_dir, ignore_errors=True)
        raise HTTPException(500, "The study could not be saved. Please upload it again.")
    audit.log(db, user.id, "upload", study_id)  # ids only, never patient data

    # 5. Hand the anonymized study (and only that, with its random key) to the worker
    status = _start_job(db, study_id, task, result.study_key, anon_dir, background_tasks)

    return {
        "study_id": study_id,
        "task": task,
        "file_count": result.file_count,
        "status": status,
        "warnings": routing_warnings + result.warnings,
    }


@router.get("")
def list_studies(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    q = db.query(Study)
    if user.role != "admin":
        q = q.filter_by(owner_id=user.id)
    studies = q.all()
    for s in studies:
        results.expire_if_stale(db, s)
    return [{"id": s.id, "task": s.task, "status": s.status, "file_count": s.file_count}
            for s in studies]


def _owned_study(db: Session, study_id: str, user: User) -> Study:
    s = db.get(Study, study_id)
    if not s or (user.role != "admin" and s.owner_id != user.id):
        raise HTTPException(404, "Study not found")
    results.expire_if_stale(db, s)  # a job stuck for too long becomes "failed"
    return s


@router.get("/{study_id}")
def get_study(study_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Status of one study. Poll this every few seconds while it is queued or processing."""
    s = _owned_study(db, study_id, user)
    audit.log(db, user.id, "view", study_id)
    return {"id": s.id, "task": s.task, "status": s.status, "file_count": s.file_count}


@router.get("/{study_id}/result")
def get_result(study_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The analysis result. Always the same shape; "result" is null until status is "done"."""
    s = _owned_study(db, study_id, user)
    audit.log(db, user.id, "view", study_id)
    return results.result_view(s)


@router.post("/{study_id}/retry")
def retry_study(
    study_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("doctor", "admin")),
):
    """Send a study to the queue again. Only for failures that are not the model's fault
    (queue down, timeout). A study the model rejected must be re-uploaded."""
    s = _owned_study(db, study_id, user)
    if s.status != "failed" or s.error_code not in results.RETRYABLE_ERRORS:
        raise HTTPException(409, "Only a study that could not be started or timed out can be retried")
    anon_dir = Path(settings.upload_dir) / study_id / "anonymized"
    key_row = db.query(KeyTable).filter_by(study_id=study_id).first()
    if not anon_dir.is_dir() or key_row is None:
        raise HTTPException(409, "The anonymized files are no longer available; please upload the study again")

    s.status = "anonymized"
    s.error_code = ""
    s.error_message = ""
    s.result_json = ""
    s.created_at = datetime.now(timezone.utc)  # the timeout clock restarts
    db.commit()
    audit.log(db, user.id, "retry", study_id)
    status = _start_job(db, study_id, s.task, key_row.random_key, anon_dir, background_tasks)
    return {"study_id": study_id, "status": status}
