"""
run_liver_ct_skeleton.py

Skeleton for the CT liver worker function the backend will call.
The structure, I/O, and error handling are final.
The MONAI inference block is a stub — the real code goes there later.
"""

from pathlib import Path
from typing import Union
import uuid

import pydicom
import SimpleITK as sitk
import numpy as np


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

MODEL_NAME = "SwinUNETR"
MODEL_VERSION = "v4"

# SwinUNETR preprocessing (same as training)
TARGET_SPACING = (1.5, 1.5, 2.0)      # mm
HU_WINDOW = (-200, 250)               # Hounsfield window
SLIDING_WINDOW = (96, 96, 64)
POSTPROC_KEEP_LARGEST_FOR_LABELS = [1] # liver only, NEVER tumor

DISCLAIMER = "Research use only, not for clinical diagnosis"


# ---------------------------------------------------------------------------
# Public API — what the backend calls
# ---------------------------------------------------------------------------

def run_liver_ct(
    input_dir: Union[str, Path],
    output_dir: Union[str, Path],
    key: str,
) -> dict:
    """
    Run the liver + tumor segmentation on an anonymized CT series.

    Args:
        input_dir:  folder containing the anonymized .dcm slices (one series)
        output_dir: folder where the worker writes the DICOM-SEG file
        key:        random job key from the backend; returned unchanged

    Returns:
        A dict with the agreed JSON structure (see fake_ct_success.json).
    """
    input_dir = Path(input_dir)
    output_dir = Path(output_dir)

    try:
        # 1. Validate input (modality, body part)
        ok, err = _validate_ct_series(input_dir)
        if not ok:
            return _error(key, err)

        # 2. DICOM series -> NIfTI volume (SimpleITK)
        try:
            volume = _dicom_series_to_sitk(input_dir)
        except Exception as e:
            return _error(key, ("UNREADABLE_DICOM", f"Could not read series: {e}"))

        # 3. Run SwinUNETR inference -> 3D mask on the resampled grid
        #    [STUB] replace with the real MONAI pipeline from the thesis repo
        mask_resampled = _run_swinunetr_stub(volume)

        # 4. Post-process: argmax is already done inside the inference step;
        #    KeepLargestConnectedComponent on LIVER only (label 1), NEVER on tumor.
        mask_resampled = _keep_largest(mask_resampled, labels=POSTPROC_KEEP_LARGEST_FOR_LABELS)

        # 5. Resample the mask back to the original CT grid
        mask = _resample_mask_to(volume, mask_resampled)

        # 6. Sanity check: did we actually find a liver?
        if int((sitk.GetArrayFromImage(mask) == 1).sum()) == 0:
            return _error(key, ("NO_LIVER_FOUND", "Model produced an empty liver mask"))

        # 7. Compute volumes and lesion count
        liver_ml, tumor_ml, lesion_count = _compute_volumes(mask)

        # 8. Write DICOM-SEG into output_dir, build from the anonymized CT's UIDs
        output_dir.mkdir(parents=True, exist_ok=True)
        seg_path = output_dir / f"{key}_seg.dcm"
        try:
            seg_study_uid, seg_series_uid = _write_dicom_seg(
                mask=mask,
                source_dicom_dir=input_dir,
                output_path=seg_path,
            )
        except OSError as e:
            return _error(key, ("OUTPUT_WRITE_FAILED", f"Could not write SEG: {e}"))

        # 9. Build the success JSON
        return {
            "key": key,
            "task": "liver_ct",
            "model": {"name": MODEL_NAME, "version": MODEL_VERSION},
            "status": "success",
            "result": {
                "liver_volume_ml": round(liver_ml, 2),
                "tumor_volume_ml": round(tumor_ml, 2),
                "lesion_count": int(lesion_count),
                "seg_file": str(seg_path),
                "seg_study_uid": seg_study_uid,
                "seg_series_uid": seg_series_uid,
                "segments": [
                    {"label": 1, "name": "liver", "color_rgb": [128, 174, 128]},
                    {"label": 2, "name": "tumor", "color_rgb": [241, 125, 125]},
                ],
            },
            "disclaimer": DISCLAIMER,
        }

    except Exception as e:
        # Catch-all: never let the worker crash the queue
        return _error(key, ("MODEL_ERROR", f"Unexpected failure: {e}"))


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------

def _validate_ct_series(input_dir: Path):
    """
    Check that the series is a CT. Body-part check is intentionally skipped here:
    the anonymizer removes StudyDescription / BodyPartExamined, and the backend
    validates the scan type before enqueuing the job.
    """
    dcms = sorted(input_dir.glob("*.dcm"))
    if not dcms:
        return False, ("UNREADABLE_DICOM", "No .dcm files found in input_dir")

    try:
        ds = pydicom.dcmread(dcms[0], stop_before_pixels=True)
    except Exception as e:
        return False, ("UNREADABLE_DICOM", f"Could not parse first DICOM: {e}")

    modality = getattr(ds, "Modality", "")
    if modality != "CT":
        return False, ("MODALITY_MISMATCH", f"Expected CT, got {modality!r}")

    return True, None


# ---------------------------------------------------------------------------
# DICOM / NIfTI helpers
# ---------------------------------------------------------------------------

def _dicom_series_to_sitk(input_dir: Path) -> sitk.Image:
    """Reuse SimpleITK, same approach as preprocessing/dicom_to_nifti.py in the thesis repo."""
    reader = sitk.ImageSeriesReader()
    dicom_files = reader.GetGDCMSeriesFileNames(str(input_dir))
    if not dicom_files:
        raise RuntimeError("SimpleITK found no DICOM series in input_dir")
    reader.SetFileNames(dicom_files)
    return reader.Execute()


def _run_swinunetr_stub(volume: sitk.Image) -> sitk.Image:
    """
    STUB — paints a fake liver (large ellipsoid) and a small tumour ellipsoid inside,
    so the backend can test the end-to-end success path and the OHIF overlay before
    the real model is plugged in.

    Real pipeline (plugged in before the final demo):
      - Spacing(target_spacing)
      - ScaleIntensityRange(HU_WINDOW -> [0, 1])
      - CropForeground
      - sliding_window_inference (96, 96, 64, overlap=0.25)
      - argmax over 3 channels (bg, liver, tumor)
    """
    arr = sitk.GetArrayFromImage(volume)
    D, H, W = arr.shape
    mask = np.zeros_like(arr, dtype=np.uint8)
    zz, yy, xx = np.ogrid[:D, :H, :W]

    # Fake liver: large ellipsoid, slightly off-centre (upper-right abdomen feel)
    cz, cy, cx = D * 0.50, H * 0.45, W * 0.40
    rz, ry, rx = D * 0.25, H * 0.20, W * 0.25
    liver = ((zz - cz) ** 2 / rz ** 2
             + (yy - cy) ** 2 / ry ** 2
             + (xx - cx) ** 2 / rx ** 2) <= 1
    mask[liver] = 1

    # Fake tumour: small ellipsoid embedded inside the liver
    tz, ty, tx = cz, cy - H * 0.05, cx - W * 0.03
    trz, try_, trx = D * 0.06, H * 0.05, W * 0.05
    tumour = ((zz - tz) ** 2 / trz ** 2
              + (yy - ty) ** 2 / try_ ** 2
              + (xx - tx) ** 2 / trx ** 2) <= 1
    mask[tumour] = 2

    out = sitk.GetImageFromArray(mask)
    out.CopyInformation(volume)
    return out


def _keep_largest(mask: sitk.Image, labels=(1,)) -> sitk.Image:
    """Keep only the largest connected component for each listed label. NEVER for tumor."""
    arr = sitk.GetArrayFromImage(mask)
    for label in labels:
        binary = (arr == label).astype(np.uint8)
        if binary.sum() == 0:
            continue
        cc = sitk.ConnectedComponent(sitk.GetImageFromArray(binary))
        stats = sitk.LabelShapeStatisticsImageFilter()
        stats.Execute(cc)
        if not stats.GetLabels():
            continue
        largest = max(stats.GetLabels(), key=stats.GetNumberOfPixels)
        largest_binary = sitk.GetArrayFromImage(cc) == largest
        # reset this label everywhere, then paint back only the largest blob
        arr[arr == label] = 0
        arr[largest_binary] = label
    out = sitk.GetImageFromArray(arr)
    out.CopyInformation(mask)
    return out


def _resample_mask_to(reference: sitk.Image, mask: sitk.Image) -> sitk.Image:
    """Nearest-neighbor resample a mask to the reference volume's grid."""
    resampler = sitk.ResampleImageFilter()
    resampler.SetReferenceImage(reference)
    resampler.SetInterpolator(sitk.sitkNearestNeighbor)
    return resampler.Execute(mask)


def _compute_volumes(mask: sitk.Image):
    """Voxel counts * spacing -> mL, plus lesion count (connected components of label 2)."""
    arr = sitk.GetArrayFromImage(mask)
    sx, sy, sz = mask.GetSpacing()          # mm
    voxel_ml = (sx * sy * sz) / 1000.0      # mm^3 -> mL

    liver_ml = float((arr == 1).sum() * voxel_ml)
    tumor_ml = float((arr == 2).sum() * voxel_ml)

    # lesion count = number of connected components of the tumor label
    tumor_binary = (arr == 2).astype(np.uint8)
    if tumor_binary.sum() == 0:
        lesion_count = 0
    else:
        cc = sitk.ConnectedComponent(sitk.GetImageFromArray(tumor_binary))
        stats = sitk.LabelShapeStatisticsImageFilter()
        stats.Execute(cc)
        lesion_count = len(stats.GetLabels())

    return liver_ml, tumor_ml, lesion_count


# ---------------------------------------------------------------------------
# DICOM-SEG writer
# ---------------------------------------------------------------------------

def _write_dicom_seg(mask: sitk.Image, source_dicom_dir: Path, output_path: Path):
    """
    Build a DICOM-SEG referencing the anonymized CT and write it to output_path.
    Returns (seg_study_uid, seg_series_uid).

    Full implementation uses `highdicom` — the shape here is what the real function
    will do:
      1. Load every .dcm of the CT series with pydicom -> list[Dataset]
      2. Study UID = the CT's StudyInstanceUID (SEG belongs to the same study)
      3. New SeriesInstanceUID generated for the SEG series
      4. Two segments:
           label 1 -> "Liver"         (SNOMED code: 10200004)
           label 2 -> "Hepatic tumor"  (SNOMED code: 4147007)
      5. Call highdicom.seg.Segmentation(...).save_as(output_path)
    """
    # Minimum real behaviour: read the source UIDs so the return value is honest.
    first = pydicom.dcmread(sorted(source_dicom_dir.glob("*.dcm"))[0], stop_before_pixels=True)
    seg_study_uid = str(first.StudyInstanceUID)
    seg_series_uid = pydicom.uid.generate_uid()

    # [STUB] highdicom-based writer goes here. For now, touch the file so the backend
    # code path (checking file exists) still works during local integration tests.
    output_path.write_bytes(b"")  # placeholder -- real SEG replaces this

    return seg_study_uid, seg_series_uid


# ---------------------------------------------------------------------------
# Error helper
# ---------------------------------------------------------------------------

def _error(key: str, code_msg) -> dict:
    code, message = code_msg
    return {
        "key": key,
        "task": "liver_ct",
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
    if len(sys.argv) != 3:
        print("Usage: python run_liver_ct_skeleton.py <input_dicom_dir> <output_dir>")
        sys.exit(1)
    result = run_liver_ct(
        input_dir=sys.argv[1],
        output_dir=sys.argv[2],
        key=f"test-{uuid.uuid4().hex[:8]}",
    )
    print(json.dumps(result, indent=2))
