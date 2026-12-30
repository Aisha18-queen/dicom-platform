# Fake worker outputs — DICOM AI platform

Sample JSON files showing the shape the two AI workers will return.
**Field names and structure are final; values are placeholders.**

## Files

| File | Scenario | Use it to test |
|---|---|---|
| `fake_mri_success.json` | MRI classifier, high-confidence glioma | Normal results card: label + 4 probability bars |
| `fake_mri_low_confidence.json` | MRI classifier, uncertain prediction | "Please review manually" warning badge |
| `fake_ct_success.json` | Liver CT, mask produced | Numbers card + "Open in viewer" button (uses `seg_study_uid` / `seg_series_uid`) |
| `fake_error.json` | Worker rejected the input | Red error banner showing `error.code` + `error.message` |

## Function signatures the workers will expose

```python
run_brain_mri(input_dir: str, key: str) -> dict
run_liver_ct(input_dir: str, key: str) -> dict
```

- `input_dir`: folder of anonymized `.dcm` files (one series)
- `key`: random job key the backend sends; returned unchanged in `"key"`

## Common wrapper fields (always present)

- `key` — the job key you sent, echoed back
- `task` — `"brain_mri"` or `"liver_ct"`
- `model` — `{name, version}`
- `status` — `"success"` or `"error"`
- `result` (on success) **or** `error` (on failure, with `code` + `message`)
- `disclaimer` — fixed research-use string, safe to display as-is

## Error codes to expect

| Code | Meaning |
|---|---|
| `MODALITY_MISMATCH` | Wrong modality (MR vs CT) |
| `SEQUENCE_MISMATCH` | Wrong MRI sequence |
| `UNREADABLE_DICOM` | Corrupted or incomplete series |
| `NO_VALID_SLICES` | Nothing to classify after filtering |
| `MODEL_ERROR` | Internal inference failure |

## Notes

- `low_confidence: true` when top MRI probability < 0.60 → UI should warn the user.
- `probabilities` always sum to ~1.0 across the 4 MRI classes.
- CT `seg_study_uid` / `seg_series_uid` are what OHIF needs to open the overlay.
- When the real worker replaces these fake files, the UI code stays unchanged.
