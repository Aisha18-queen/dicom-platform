"""Make a BIGGER fake CT study (40 slices of 64x64 pixels) as a zip.

The default fake CT (sample_data/fake_ct_study.zip) is only 2x2 pixels, which is too small
for the worker stub to paint a visible liver and tumour. FAKE patient data only.

Usage, from the backend folder:
    python -m tools.make_sample_ct
    python tools/upload_sample.py sample_data/fake_ct_big.zip
"""
import tempfile
import zipfile
from pathlib import Path

from tests.fake_dicom import make_fake_study

OUT = Path("sample_data/fake_ct_big.zip")

OUT.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    make_fake_study(Path(tmp) / "ct", slices=40, size=64)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((Path(tmp) / "ct").iterdir()):
            z.write(f, f.name)
print(f"Created {OUT} (40 slices of 64x64, fake patient DOE^JOHN)")
