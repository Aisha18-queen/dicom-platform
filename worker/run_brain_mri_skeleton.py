"""
run_brain_mri_skeleton.py

Skeleton for the brain MRI classifier worker function the backend will call.
The structure, I/O, and error handling are final.
The EfficientNetB3 inference block is a stub -- the real code goes there later.

Accepts either:
  - PNG/JPG images   -> fed directly to the model (same as Kaggle training)
  - DICOM .dcm files -> converted to RGB 2D images first
"""

from pathlib import Path
from typing import Union
import uuid


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

MODEL_NAME = "EfficientNetB3"
MODEL_VERSION = "v1"

IMG_SIZE = (224, 224)
CLASS_NAMES = ["glioma", "meningioma", "notumor", "pituitary"]
LOW_CONFIDENCE_THRESHOLD = 0.60

IMG_EXTENSIONS = {".png", ".jpg", ".jpeg"}
DICOM_EXTENSIONS = {".dcm"}

DISCLAIMER = "Research use only, not for clinical diagnosis"


# ---------------------------------------------------------------------------
# Public API -- what the backend calls
# ---------------------------------------------------------------------------

def run_brain_mri(input_dir: Union[str, Path], key: str) -> dict:
    """
    Run the brain MRI classifier on a folder of images (PNG/JPG) or DICOM slices.

    Args:
        input_dir: folder containing .png/.jpg files OR anonymized .dcm files
        key:       random job key from the backend; returned unchanged

    Returns:
        A dict with the agreed JSON structure (see fake_mri_success.json).
    """
    input_dir = Path(input_dir)

    try:
        # 1. Figure out what kind of input we got
        files = list(input_dir.iterdir())
        exts = {f.suffix.lower() for f in files}

        if exts & IMG_EXTENSIONS:
            images, aggregation = _load_png_jpg(input_dir)
        elif exts & DICOM_EXTENSIONS:
            # Modality / sequence check on the first DICOM
            ok, err = _validate_mri_series(input_dir)
            if not ok:
                return _error(key, err)
            images, aggregation = _dicom_to_rgb_images(input_dir)
        else:
            return _error(key, ("UNREADABLE_INPUT",
                                "Expected .png, .jpg or .dcm files in input_dir"))

        if not images:
            return _error(key, ("NO_VALID_SLICES",
                                "No usable images after filtering"))

        # 2. Run EfficientNetB3 on each image, average probabilities
        #    [STUB] replace with the real Keras inference
        probs = _run_efficientnet_stub(images)  # shape (4,) averaged over images

        # 3. Decide final class + confidence
        best_idx = int(_argmax(probs))
        prediction = CLASS_NAMES[best_idx]
        confidence = float(probs[best_idx])

        return {
            "key": key,
            "task": "brain_mri",
            "model": {"name": MODEL_NAME, "version": MODEL_VERSION},
            "status": "success",
            "result": {
                "prediction": prediction,
                "confidence": round(confidence, 4),
                "probabilities": {
                    name: round(float(p), 4) for name, p in zip(CLASS_NAMES, probs)
                },
                "slices_used": len(images),
                "aggregation": aggregation,
                "low_confidence": confidence < LOW_CONFIDENCE_THRESHOLD,
            },
            "disclaimer": DISCLAIMER,
        }

    except Exception as e:
        return _error(key, ("MODEL_ERROR", f"Unexpected failure: {e}"))


# ---------------------------------------------------------------------------
# Input loading helpers
# ---------------------------------------------------------------------------

def _load_png_jpg(input_dir: Path):
    """Load PNG/JPG files in the folder as RGB 224x224 PIL images."""
    from PIL import Image
    paths = sorted(p for p in input_dir.iterdir()
                   if p.suffix.lower() in IMG_EXTENSIONS)
    images = [Image.open(p).convert("RGB").resize(IMG_SIZE) for p in paths]
    aggregation = "single_image" if len(images) == 1 else "mean_probability_over_images"
    return images, aggregation


def _dicom_to_rgb_images(input_dir: Path):
    """
    Convert each .dcm slice to a 224x224 RGB PIL image.
      1. Read pixel data with pydicom, apply rescale slope/intercept
      2. Normalize to 0..255 (min-max)
      3. Skip near-empty slices (mean < 10 on 8-bit)
      4. Resize to 224x224, convert to RGB
    """
    import pydicom
    import numpy as np
    from PIL import Image

    images = []
    for p in sorted(input_dir.glob("*.dcm")):
        try:
            ds = pydicom.dcmread(p)
            arr = ds.pixel_array.astype("float32")
            slope = float(getattr(ds, "RescaleSlope", 1.0))
            intercept = float(getattr(ds, "RescaleIntercept", 0.0))
            arr = arr * slope + intercept
        except Exception:
            continue  # skip unreadable slice

        rng = arr.max() - arr.min()
        if rng < 1e-6:
            continue
        norm = (arr - arr.min()) / rng * 255.0
        norm = norm.astype("uint8")

        if norm.mean() < 10:
            continue  # near-empty slice (top/bottom of the brain)

        img = Image.fromarray(norm).convert("RGB").resize(IMG_SIZE)
        images.append(img)

    aggregation = "mean_probability_over_slices"
    return images, aggregation


# ---------------------------------------------------------------------------
# DICOM MRI validation
# ---------------------------------------------------------------------------

def _validate_mri_series(input_dir: Path):
    """Check modality and T1-weighted sequence from the first DICOM."""
    import pydicom

    dcms = sorted(input_dir.glob("*.dcm"))
    try:
        ds = pydicom.dcmread(dcms[0], stop_before_pixels=True)
    except Exception as e:
        return False, ("UNREADABLE_DICOM", f"Could not parse first DICOM: {e}")

    if getattr(ds, "Modality", "") != "MR":
        return False, ("MODALITY_MISMATCH",
                       f"Expected MR, got {getattr(ds, 'Modality', '')!r}")

    desc = (getattr(ds, "SeriesDescription", "") or "").lower()
    looks_like_t1 = "t1" in desc and "flair" not in desc and "t2" not in desc

    if not looks_like_t1:
        # fallback: typical T1 has short TR/TE
        tr = float(getattr(ds, "RepetitionTime", 9999))
        te = float(getattr(ds, "EchoTime", 9999))
        if not (tr < 1000 and te < 30):
            return False, ("SEQUENCE_MISMATCH",
                           f"Series description {desc!r} is not T1-weighted")

    return True, None


# ---------------------------------------------------------------------------
# Inference stub
# ---------------------------------------------------------------------------

def _run_efficientnet_stub(images):
    """
    STUB -- replace with real inference:
      from tensorflow.keras.models import load_model
      from tensorflow.keras.applications.efficientnet import preprocess_input
      model = load_model("/models/best_model_brain.keras")
      arr = preprocess_input(np.array(images, dtype="float32"))
      probs_per_img = model.predict(arr, verbose=0)   # shape (N, 4)
      return probs_per_img.mean(axis=0)
    For now returns a hard-coded dummy probability vector so the pipeline runs.
    """
    return [0.6, 0.2, 0.15, 0.05]


# ---------------------------------------------------------------------------
# Tiny helpers (no numpy needed for the stub)
# ---------------------------------------------------------------------------

def _argmax(xs):
    best, best_i = xs[0], 0
    for i, v in enumerate(xs[1:], start=1):
        if v > best:
            best, best_i = v, i
    return best_i


def _error(key: str, code_msg) -> dict:
    code, message = code_msg
    return {
        "key": key,
        "task": "brain_mri",
        "model": {"name": MODEL_NAME, "version": MODEL_VERSION},
        "status": "error",
        "error": {"code": code, "message": message},
        "disclaimer": DISCLAIMER,
    }


# ---------------------------------------------------------------------------
# Local test entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import json, sys
    if len(sys.argv) != 2:
        print("Usage: python run_brain_mri_skeleton.py <input_dir>")
        sys.exit(1)
    result = run_brain_mri(
        input_dir=sys.argv[1],
        key=f"test-{uuid.uuid4().hex[:8]}",
    )
    print(json.dumps(result, indent=2))
