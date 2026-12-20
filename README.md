# Deployed Link : > https://34.100.143.167.sslip.io

# Pack Artwork Checker & Version Tracker

Automated packaging compliance checker and 5-stage human approval tracker built with **FastAPI**, **SQLite (WAL + hash-chained audit log)**, **RapidOCR + OpenCV**, and **React + TypeScript + Tailwind CSS**.

---

## Quick Start (Local)

### 1. Install Python dependencies
```bash
pip install -r requirements.txt
```

### 2. Generate `output/check_results.csv` (A01–A12)
```bash
python -m app.cli
```
Inspect a single artwork image from the CLI:
```bash
python -m app.cli --image data/artworks/A02_v2_Rosemary_Hair_Growth_Oil.png
```

### 3. Build Frontend & Run Web App (Single Server)
```bash
cd frontend
npm install
npm run build
cd ..
uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```
Open **http://127.0.0.1:8000** in your browser.
- Use **"Load A02 Demo"** in the left sidebar to explore a pre-populated `v1 (rejected) → v2` review flow, or click **Upload Artwork** to test an unseen pack image.
- Use the **"Acting as:"** role switcher in the top bar to walk through the 5 approval roles (`Design lead → Brand manager → Regulatory → Quality → Print vendor`) and test permission checks (e.g., uploader self-approval block).

*(Optional)* Set `OPENAI_API_KEY` or `GEMINI_API_KEY` to use an LLM for Rule 3.1 paraphrase verification; without a key, the built-in offline semantic matcher runs automatically.

---

## Run via Docker (Recommended for Deployment)

```bash
docker compose up --build
```
The app starts on **http://localhost:8000**, persisting the SQLite database and uploaded images in `./storage`.

---

## Run Automated Tests

```bash
pytest -v
```
Covers:
- `A01`–`A12` accuracy + `output/check_results.csv` schema validation + `A02_v2` verification
- Synthetic unseen artwork generalization (`₹`, `Expiry:`, paraphrased claims, swapped ingredients, undersized text)
- Full `v1 → reject → v2 → 5-step approval` lifecycle, RBAC / self-approval blocks (`403`), required rejection comment (`400`), single `READY_TO_PRINT` constraint, CSV export, SPA serving, and SQLite audit-chain tamper detection.

---

## Project Structure

- `app/ocr_engine.py` — Panel splitter, RapidOCR extraction, 3x crop recovery, Otsu ink-height measurement
- `app/claims_ai.py` — Rule 3.2/3.3 regex guards & hybrid Rule 3.1 semantic claim checker
- `app/checker.py` — Rules `1.1`–`3.3` compliance engine
- `app/cli.py` — Batch exporter generating `output/check_results.csv`
- `app/db.py` & `app/audit.py` — SQLite schema, triggers, partial unique index, SHA-256 hash chain
- `app/workflow.py` & `app/main.py` — Sequential workflow state machine & FastAPI REST + SPA server
- `frontend/` — React + TypeScript + Vite + Tailwind reviewer UI
- `BUILD_LOG.md` — Detailed design notes on fixed rules vs. AI and edge-case mitigations
