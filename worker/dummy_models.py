"""DUMMY workers: they return FAKE results in the agreed JSON shape.

They exist so the whole flow (queue, statuses, result page) can be built and
tested before the real models arrive. Every answer carries "dummy": true, so
nobody can mistake it for a real analysis. The field names follow the sample
files in worker/samples/ (written by the ML teammate). The real functions must
return the same shape:

    run_brain_mri(input_dir, key) -> dict
    run_liver_ct(input_dir, output_dir, key) -> dict   (writes the DICOM-SEG into output_dir)
"""
from pathlib import Path

DISCLAIMER = "Research use only, not for clinical diagnosis"


def _count_slices(input_dir) -> int:
    return len(list(Path(input_dir).glob("*.dcm")))


def dummy_brain_mri(input_dir, key: str) -> dict:
    return {
        "key": key,
        "task": "brain_mri",
        "status": "success",
        "dummy": True,
        "model": {"name": "DUMMY (not a real model)", "version": "0"},
        "result": {
            "prediction": "meningioma",
            "confidence": 0.942,
            "probabilities": {"glioma": 0.038, "meningioma": 0.942, "notumor": 0.012, "pituitary": 0.008},
            "slices_used": _count_slices(input_dir),
            "aggregation": "mean_probability",
            "low_confidence": False,
        },
        "disclaimer": DISCLAIMER,
    }


def dummy_liver_ct(input_dir, output_dir, key: str) -> dict:
    return {
        "key": key,
        "task": "liver_ct",
        "status": "success",
        "dummy": True,
        "model": {"name": "DUMMY (not a real model)", "version": "0"},
        "result": {
            "liver_volume_ml": 1530.4,
            "tumor_volume_ml": 42.8,
            "lesion_count": 2,
            # A real worker writes a DICOM-SEG into output_dir and fills these three in.
            # The dummy has no segmentation, so the frontend must hide "Open in viewer" when they are null.
            "seg_file": None,
            "seg_study_uid": None,
            "seg_series_uid": None,
            "segments": [
                {"label": 1, "name": "liver", "color_rgb": [128, 174, 128]},
                {"label": 2, "name": "tumor", "color_rgb": [241, 125, 125]},
            ],
        },
        "disclaimer": DISCLAIMER,
    }
