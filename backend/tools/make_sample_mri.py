"""Turns a folder of PNG/JPG brain MRI pictures into a FAKE DICOM MR series, so the whole
platform (upload, task check, T1 check, anonymizer, worker) can be tested with them.

Run from the backend folder:
    python -m tools.make_sample_mri <folder_with_images>

Output: sample_data/fake_mri_study.zip  (fake patient "DOE^JANE"; each picture becomes a slice)
For testing only: a set of unrelated pictures is NOT a real series.
"""
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, generate_uid

MR_IMAGE_STORAGE = "1.2.840.10008.5.1.4.1.1.4"
EXTENSIONS = {".png", ".jpg", ".jpeg"}
MAX_IMAGES = 30


def make_slice(path: Path, pixels: np.ndarray, study_uid: str, series_uid: str, number: int) -> None:
    sop_uid = generate_uid()
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = MR_IMAGE_STORAGE
    meta.MediaStorageSOPInstanceUID = sop_uid
    meta.TransferSyntaxUID = ExplicitVRLittleEndian

    ds = FileDataset(str(path), {}, file_meta=meta, preamble=b"\0" * 128,
                     is_implicit_VR=False, is_little_endian=True)
    ds.SOPClassUID = MR_IMAGE_STORAGE
    ds.SOPInstanceUID = sop_uid
    ds.StudyInstanceUID = study_uid
    ds.SeriesInstanceUID = series_uid

    # Fake patient: the anonymizer must remove all of this.
    ds.PatientName = "DOE^JANE"
    ds.PatientID = "PID-12345678"
    ds.PatientBirthDate = "19900101"
    ds.PatientSex = "F"
    ds.InstitutionName = "General Hospital Lyon"
    ds.StudyDate = "20240315"

    # What the platform needs: MR, brain, and a T1-weighted sequence.
    ds.Modality = "MR"
    ds.BodyPartExamined = "BRAIN"
    ds.SeriesDescription = "AX T1 (fake)"
    ds.ScanningSequence = "SE"
    ds.RepetitionTime = 500
    ds.EchoTime = 15
    ds.InstanceNumber = number

    rows, columns = pixels.shape
    ds.Rows = rows
    ds.Columns = columns
    ds.BitsAllocated = 8
    ds.BitsStored = 8
    ds.HighBit = 7
    ds.PixelRepresentation = 0
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.PixelData = pixels.tobytes()

    ds.save_as(path, enforce_file_format=True)


def main(image_folder: str) -> None:
    images = sorted(p for p in Path(image_folder).iterdir() if p.suffix.lower() in EXTENSIONS)
    if not images:
        sys.exit("No .png / .jpg files found in that folder")
    if len(images) > MAX_IMAGES:
        print(f"Using the first {MAX_IMAGES} of {len(images)} images")
        images = images[:MAX_IMAGES]

    out = Path("sample_data")
    folder = out / "fake_mri_study"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)

    study_uid, series_uid = generate_uid(), generate_uid()
    for number, path in enumerate(images, start=1):
        pixels = np.array(Image.open(path).convert("L"), dtype=np.uint8)
        make_slice(folder / f"IM{number:04d}_DOE_JANE.dcm", pixels, study_uid, series_uid, number)

    zip_path = shutil.make_archive(str(out / "fake_mri_study"), "zip", folder)
    print(f"Created {zip_path} from {len(images)} images")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m tools.make_sample_mri <image_folder>")
    main(sys.argv[1])
