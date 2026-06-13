FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Pre-create runtime directories so volume mounts don't land as root-owned
RUN mkdir -p /app/data /app/responses

# System deps:
#   tesseract-ocr    — OCR fallback for scanned PDFs
#   libmagic1        — file type detection (python-magic)
#   libgl1 + libglib2.0-0 — OpenCV / Pillow native libs
#   libgomp1         — OpenMP, required by onnxruntime (used by fastembed)
#   poppler-utils    — PDF utilities used by some unstructured parsers
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    libmagic1 \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    poppler-utils \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies first (separate layer for Docker cache reuse).
# This layer is only rebuilt when pyproject.toml changes.
COPY pyproject.toml README.md ./
RUN pip install --upgrade pip && pip install .

# Copy application code after deps — so code changes don't bust the dep cache
COPY app ./app
COPY scripts ./scripts

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
