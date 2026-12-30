# AI workers — handoff package for backend integration

Target: local end-to-end test on Thursday.

## What's in this folder

| File | What it is |
|---|---|
| `run_brain_mri_skeleton.py` | MRI worker function. Structure final, inference stubbed. |
| `run_liver_ct_skeleton.py` | CT worker function. Structure final, inference + SEG writer stubbed. |
| `fake_mri_success.json` | Example MRI output (high confidence) |
| `fake_mri_low_confidence.json` | Example MRI output (low confidence, warn the user) |
| `fake_ct_success.json` | Example CT output (volumes + SEG path + UIDs) |
| `fake_error.json` | Example error response (any task) |

## Function signatures

```python
from run_brain_mri_skeleton import run_brain_mri
from run_liver_ct_skeleton  import run_liver_ct

mri_result = run_brain_mri(input_dir="/path/to/mri_images", key="abc-123")
ct_result  = run_liver_ct (input_dir="/path/to/ct_series",  output_dir="/path/to/results", key="xyz-789")
```

Both return the exact JSON shape in the fake files.

## MRI input (flexible)

- **PNG / JPG files**: fed directly to the model (same as training).
- **DICOM .dcm files**: converted on the fly (RGB, 224x224, T1-weighted check).

The worker picks the right path by looking at file extensions in `input_dir`.

## CT input (DICOM only)

- Folder of anonymized `.dcm` files for one CT series.
- The worker checks `Modality == "CT"` and `StudyDescription` contains
  a liver/abdomen keyword.

## CT output details

- `seg_file`: absolute path to the DICOM-SEG written inside `output_dir`.
- `seg_study_uid`: equals the CT's `StudyInstanceUID` (SEG shares the study).
- `seg_series_uid`: a fresh UID the worker generates for the SEG series.
- Backend owns Orthanc. The worker only writes the file, never uploads it.

## Error codes

### Shared

| Code | Meaning |
|---|---|
| `MODALITY_MISMATCH` | Wrong modality (MR vs CT) |
| `UNREADABLE_DICOM` | Corrupted or incomplete DICOM |
| `MODEL_ERROR` | Internal inference failure |

### Brain MRI

| Code | Meaning |
|---|---|
| `UNREADABLE_INPUT` | Folder has no .dcm / .png / .jpg files |
| `NO_VALID_SLICES` | All slices discarded after filtering |

(The T1-weighted sequence check is done by the backend before the job is enqueued,
so the worker does not emit `SEQUENCE_MISMATCH`.)

### Liver CT

| Code | Meaning |
|---|---|
| `NO_LIVER_FOUND` | Empty liver mask |
| `OUTPUT_WRITE_FAILED` | Could not write the SEG file in `output_dir` |

(Body-part validation is done by the backend before the job is enqueued — the
anonymizer removes `StudyDescription` / `BodyPartExamined`, so the worker cannot
check these itself.)

## Dependencies (minimal set to run the skeletons)

```
pip install pydicom SimpleITK pillow
```

Optional (only needed once the real inference lands):
```
pip install tensorflow==2.19.0          # for the MRI model
pip install torch monai==1.5.2 highdicom # for the CT model
```

## How to test today

Run each skeleton from the command line — they'll return valid JSON:

```bash
# MRI with PNG test images
python run_brain_mri_skeleton.py ./test_images

# CT with a DICOM series
python run_liver_ct_skeleton.py ./test_ct_series ./output
```

## What's stubbed and why

- `_run_efficientnet_stub` in the MRI worker returns a fixed probability vector.
- `_run_swinunetr_stub` in the CT worker returns an empty mask.
- `_write_dicom_seg` creates an empty placeholder file.

The real inference and SEG writer will be plugged in before the final demo.
**None of the JSON field names or structure will change** — only the values
inside `result` will become real instead of placeholder.

## Timeline

- **This week:** backend integrates both workers behind the queue + results page.
- **Thursday:** local end-to-end test with the whole team (upload -> anonymize -> worker -> page).
- **Before demo:** Wafa swaps the two inference stubs with the real code.
