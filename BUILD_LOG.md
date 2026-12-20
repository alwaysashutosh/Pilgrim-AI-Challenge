# BUILD_LOG — Pack Artwork Checker & Version Tracker

## 1. System Overview

This system replaces ad-hoc WhatsApp/email artwork reviews with:
1. An **automated compliance checking engine** (`app/ocr_engine.py`, `app/checker.py`, `app/claims_ai.py`) that inspects pack artwork images against `data/rules.md` and `data/product_master.csv` within seconds, pinning each defect by panel and pixel bounding box.
2. A **5-stage sequential human approval workflow & tamper-evident ledger** (`app/db.py`, `app/workflow.py`, `app/audit.py`, `app/main.py`) backed by SQLite (WAL mode) and a React reviewer UI (`frontend/`).

---

## 2. How the Checking Pipeline Works

1. **Panel Segmentation (`app/ocr_engine.py`)**:
   - Landscape dual-panel pack layouts (`width >= 1.05 * height`) are split along the lowest-variance central column gutter into `FRONT` and `BACK` panels; single-panel uploads are processed as `SINGLE`.
2. **OCR + Pixel Ink-Height Measurement (`RapidOCR` + `OpenCV`)**:
   - Each panel is scanned at native resolution using `RapidOCR` (`onnxruntime`).
   - Any detection with confidence `< 0.85` (such as small footer declarations like `Manufactured by:` on `A02`, `A08`, and `A11`) triggers a **3x bicubic-upscaled crop recovery pass** so small address/PIN details are not lost.
   - For every text line, we compute **actual rendered ink height (`ink_height_px`)** using Otsu thresholding inside the bounding box. This measures true glyph height rather than padded detector boxes.
3. **Product Master Resolution (`app/checker.py`)**:
   - Large display title lines (`ink_height_px >= 24px`) are matched against `data/product_master.csv` via fuzzy ratio (or an optional SKU override at upload time), while preserving the raw OCR string for strict spelling verification.
4. **Rule Execution & Traceability**:
   - Every finding emits an `UPPER_SNAKE_CASE` `error_type`, exact `rule_id` (`1.1`–`3.3`), `panel`, `bbox`, `source` (`RULE` / `GEOMETRY` / `AI`), and actionable `detail`.

---

## 3. Design Decision: Fixed Rules vs. Geometry vs. AI

A core design principle of this project is **never using an LLM where deterministic code is faster, cheaper, and strictly verifiable**, and reserving AI strictly for natural-language ambiguity.

| Rule(s) | Mechanism | Why Fixed / Geometry / AI? |
|---|---|---|
| **1.1 – 1.12** Mandatory declarations, master values, units, PIN codes, ingredient completeness & order | **Fixed Deterministic Rules** (regex, exact/set comparisons, ordered sequence check) | Regulatory declarations like `MRP Rs 449`, `200 ml` vs `200 g`, 6-digit PIN codes, and exact INCI ingredient order (`Aqua; Glycerin; ...`) have zero ambiguity. Deterministic checks guarantee 0% hallucination and exact repeatability. |
| **2.1** Legibility (`MRP` & `Net Qty` >= `Ingredients` text size) | **Fixed Computer-Vision Geometry** (`ink_height_px` comparison) | Vision-language models frequently read micro-text (`A11` `MRP Rs 649.00` at `5.0px`) and overlook that it is smaller than the `13.0px` ingredients list. Measuring rendered pixel ink height catches micro-text reliably. A `0.85` tolerance ratio avoids false alarms when equal-size lines differ only by descenders (`g`/`y`/`p`). |
| **2.2** Spelling of product name, section headings, and ingredients | **Fixed Character-Level Diff** (fuzzy band `75–99` vs exact compact match) | Typos like `10% Niacinamde` and `DIRECTONS` (`A07`) require character-level precision; ignoring harmless OCR space-merging (e.g. `SodiumBenzoate`) prevents false positives while catching real spelling mistakes. |
| **3.2 & 3.3** Forbidden medical (`cure`, `treat`, `heal`, ...) & absolute (`100%`, `guaranteed`, `miracle`, ...) words | **Fixed Regex Guards** (including OCR-merged text checks) | Legal blocklists are strict rules. Word-boundary and prefix-guarded patterns catch both clean text and OCR-collapsed bullets (`·Cureshair`, `·100%guaranteedresults` in `A04`). |
| **3.1** Approved claims vs. paraphrased wording | **Hybrid: Deterministic + AI Semantic Check** (LLM API when configured + offline DP word-segmentation & synonym matcher) | Rule 3.1 explicitly allows claims *"that say the same thing in different words"*. Exact string matching causes false alarms on valid paraphrases (e.g. `"Works for every skin type"` for `"Suitable for all skin types"`). AI evaluates semantic equivalence on unmatched front-panel claims, while an offline DP word-splitter + synonym fallback ensures the app works with zero external API keys. |

---

## 4. Real Edge Cases Encountered & Mitigated

1. **Micro-Text MRP (`A11`)**: `A11` renders `MRP Rs 649.00` at `5.0px` ink height (vs `13.0px` ingredients) and omits `"Inclusive of all taxes"`. Native-resolution OCR + Otsu `ink_height_px` catches both `FONT_SIZE_VIOLATION` (`Rule 2.1`) and `MISSING_TAX_INCLUSIVE_TEXT` (`Rule 1.4`).
2. **Low-Confidence Footer Lines (`A02`, `A08`, `A11`)**: Small `Manufactured by:` lines scored `0.52–0.55` at 1x. Adding 3x upscaled crop recovery raised confidence to `> 0.92`, eliminating false `MISSING_MANUFACTURER_DETAILS` alerts on clean packs (`A08`).
3. **OCR Space Collapse (`A04`, synthetic unseen packs)**: OCR occasionally drops spaces (`·Cureshair fall in2weeks`, `·100%guaranteedresults`, `·Worksforevery skin type`). Added prefix-guarded patterns for 3.2/3.3 and dynamic-programming word segmentation for offline 3.1 claim matching.
4. **Rupee Symbol (`₹`) Recognition**: RapidOCR's default dictionary often decodes `₹` as `?` on unseen fonts (`MRP?649`). The MRP parser accepts `Rs`, `Ra`, `INR`, `₹`, or `?` directly following `MRP`.
5. **Tesseract DLL Relocation / Windows `onnxruntime` Import Order**: System `tesseract.exe` failed in sandboxed Windows (`WinError 623`), so we standardized on self-contained `rapidocr-onnxruntime` and preloaded `onnxruntime` in `app/__init__.py` and `tests/conftest.py`.

---

## 5. Trust, Permissions & Hard Limits

- **Human-in-the-Loop Hard Limit**: Automated checks never transition a version to `READY_TO_PRINT`. Every version starts at Step 1 (`DESIGN_LEAD`) in `IN_REVIEW` and requires sequential sign-off across `Design lead -> Brand manager -> Regulatory -> Quality -> Print vendor`.
- **RBAC & Separation of Duties**: Uploaders cannot approve their own versions (`403 Forbidden`), out-of-order role actions are rejected (`403 Forbidden`), and rejections require a non-empty comment (`400 Bad Request`).
- **Single Final Version Invariant**: Enforced in both application transactions and a SQLite partial unique index (`idx_one_ready_to_print` on `artwork_versions(family_id) WHERE status = 'READY_TO_PRINT'`).
- **Tamper-Evident History**: Every workflow transition appends to `audit_events`, protected by SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers (`trg_audit_no_update`, `trg_audit_no_delete`) plus a `SHA-256` hash chain (`prev_hash` -> `entry_hash`) verifiable at `/api/audit/verify` and in the UI.
