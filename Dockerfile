# Stage 1: Build React SPA
FROM node:24-alpine AS frontend-builder
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Python FastAPI + RapidOCR runtime
FROM python:3.11-slim
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STORAGE_DIR=/app/storage

# OpenCV & ONNX Runtime system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Pre-warm RapidOCR ONNX models at image build time for instant offline startup
RUN python -c "from rapidocr_onnxruntime import RapidOCR; RapidOCR()"

COPY app/ ./app/
COPY data/ ./data/
COPY output/ ./output/
COPY BUILD_LOG.md README.md pyproject.toml ./
COPY --from=frontend-builder /frontend/dist ./frontend/dist

RUN mkdir -p /app/storage/uploads

EXPOSE 8000
VOLUME ["/app/storage"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
