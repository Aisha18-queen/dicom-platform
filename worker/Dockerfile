# One image per model. Pick the libraries with a build argument:
#   REQUIREMENTS=requirements.mri.txt     brain MRI worker (TensorFlow joins later)
#   REQUIREMENTS=requirements.liver.txt   liver CT worker (PyTorch + MONAI join later)
FROM python:3.12-slim
ARG REQUIREMENTS=requirements.mri.txt
WORKDIR /code
COPY requirements.*.txt ./
RUN pip install --no-cache-dir -r ${REQUIREMENTS}
COPY . /code/worker
CMD ["celery", "-A", "worker.celery_app", "worker", "--loglevel=info"]
