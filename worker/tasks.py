"""The worker task. It runs in the COMPUTE zone: it only sees the anonymized folder
and the random key, and it reports back to the backend over HTTP.

One worker image per model, each listening to its own queue:
    celery -A worker.celery_app worker -Q brain_mri     (image with the MRI libraries)
    celery -A worker.celery_app worker -Q liver_ct      (image with the CT libraries)
"""
import os
from pathlib import Path

import httpx

from .celery_app import app

BACKEND_URL = os.environ.get("BACKEND_URL", "http://backend:8000")
WORKER_SECRET = os.environ.get("WORKER_SECRET", "dev-worker-secret")
TRANSFER_DIR = Path(os.environ.get("TRANSFER_DIR", "/data/transfer"))


def _post(path: str, body=None) -> None:
    response = httpx.post(f"{BACKEND_URL}{path}", json=body,
                          headers={"X-Worker-Secret": WORKER_SECRET}, timeout=30)
    response.raise_for_status()


def _run_model(task: str, key: str, input_dir: Path, output_dir: Path) -> dict:
    # The model code is imported only here, so the MRI image does not need the CT
    # libraries (and the other way round).
    if task == "brain_mri":
        from .run_brain_mri_skeleton import run_brain_mri
        return run_brain_mri(input_dir, key)
    if task == "liver_ct":
        from .run_liver_ct_skeleton import run_liver_ct
        return run_liver_ct(input_dir, output_dir, key)
    raise ValueError(f"Unknown task: {task}")


@app.task(name="worker.run_job")
def run_job(key: str, task: str) -> None:
    input_dir = TRANSFER_DIR / key / "input"
    output_dir = TRANSFER_DIR / key / "output"
    output_dir.mkdir(parents=True, exist_ok=True)

    _post(f"/internal/jobs/{key}/processing")
    try:
        payload = _run_model(task, key, input_dir, output_dir)
    except Exception:
        payload = {"key": key, "task": task, "status": "error",
                   "error": {"code": "MODEL_ERROR", "message": "The model failed to run."}}
    _post("/internal/results", payload)
