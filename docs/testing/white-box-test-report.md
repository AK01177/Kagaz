# QA-17 White-Box Testing and Code Coverage Report

## 1. Executive Summary

This report documents the white-box unit and integration testing performed for the Kagaz FastAPI backend under **Issue #193 (`QA-17`)**.

| Metric | Baseline Run | Final Run | Delta |
|---|---|---|---|
| **Recorded Base Commit** | `5d14561c570a946d6ef8a70e7b2acad4eaf4b1c4` (`Arsh`) | `5d14561c570a946d6ef8a70e7b2acad4eaf4b1c4` + QA-17 fixes/tests | — |
| **Total Collected Items** | 888 | 923 | +35 |
| **Passed** | 837 | **896** | **+59** |
| **Failed** | 24 | **0** | **-24 (fixed)** |
| **Skipped** | 25 | 25 | 0 |
| **Expected Failures (`xfail`)** | 2 | 2 | 0 |
| **Statements Covered** | 5,033 / 5,622 (89.52%) | **5,266 / 5,627 (93.58%)** | **+4.06%** |
| **Branches Covered** | 201 partial / 1,320 total branches | **1,119 / 1,320 (84.77%, 155 partial)** | **-46 partial branches** |
| **Combined Statement + Branch Coverage** | 87.35% | **91.91% (`92%`)** | **+4.56%** |

### Course 100% Coverage Target Assessment
- **Achieved 100% overall coverage?** **No.** Combined statement + branch coverage reached **91.91%** (`93.58%` statement coverage, `84.77%` branch coverage).
- **Achieved 100% in critical core modules:** Yes — `main.py`, `api/health.py`, `app/api/routes/assistant.py`, `app/api/routes/documents.py`, `app/api/routes/notifications.py`, `app/api/routes/workflow.py`, `app/core/permissions.py`, `app/crud/validation.py`, `services/password.py`, `services/document_access.py`, `services/document_types.py`, `services/llm.py`, `storage/document_storage.py`, `storage/s3_document_storage.py`, and all 11 Pydantic schema modules under `app/schemas/` reached **100.00%**.
- **Documented reasons for remaining shortfall (8.09%):** See Section 6 (PostgreSQL+pgvector-only SQL/embedding paths, Windows ARM64 missing `psycopg2-binary` / `rapidocr_onnxruntime` native wheels, CLI/demo utilities `app/db/seed_demo.py` & `scripts/reindex_policies.py`, and defensive `ImportError`/OS fallback branches).

---

## 2. Test Execution Environment & Command

- **Repository Branch:** `Arsh`
- **Base Commit SHA:** `5d14561c570a946d6ef8a70e7b2acad4eaf4b1c4`
- **Platform:** Windows 11 ARM64 (`win32`), Python `3.13.15`
- **Test Runner:** `pytest 9.1.1`, `pytest-cov 7.1.0`, `coverage.py 7.18.0` (`branch = True` configured in `backend/.coveragerc`)
- **Database Backend Used for Suite:** SQLite in-memory (`sqlite:///:memory:`) with `PRAGMA foreign_keys=ON`
- **Final Test Command (run from `backend/`):**
  ```powershell
  ..\.venv\Scripts\python.exe -m pytest tests -p no:cacheprovider --basetemp=.pytest_tmp -v --cov=. --cov-report=term-missing --cov-report=xml:coverage.xml --cov-report=json:coverage.json
  ```
- **Saved Evidence Artifacts in Repository:**
  - [pytest-final-summary.txt](file:///c:/Users/arshr/Documents/Kagaz/docs/testing/pytest-final-summary.txt) — verbatim final `pytest` output and `--cov-report=term-missing` module table.
  - [coverage-summary.json](file:///c:/Users/arshr/Documents/Kagaz/docs/testing/coverage-summary.json) — machine-readable statement/branch counts and missing lines/branches per file.

---

## 3. Defects Found & Fixed During White-Box Testing

### Defect 1: Absent (`None`) Extracted Fields & `0.0` Confidence Leaking During Reclassification / Classification Correction
- **Affected File:** [`backend/api/documents.py`](file:///c:/Users/arshr/Documents/Kagaz/backend/api/documents.py) (`correct_classification` and `reclassify_document`)
- **Root Cause:** `services/upload.py` and `run_extraction` filtered out absent (`None`) schema fields before storing `extracted_fields` and `extracted_confidence`. However, `PATCH /api/documents/{id}/classification` and `POST /api/documents/{id}/classify` stored unfiltered `extraction.to_flat_dict()` and `extraction.get_field_confidences()`, inserting `0.0` confidence scores for optional absent fields (such as `tax_id` or `due_date`). Downstream `validate_document()` (`services/validation.py`) treats any field confidence `< 0.65` as `LOW_CONFIDENCE_*`, falsely forcing compliant documents into `REVIEW_REQUIRED`.
- **Fix:** Added shared helper `_filter_extracted_fields()` in [`backend/api/documents.py`](file:///c:/Users/arshr/Documents/Kagaz/backend/api/documents.py) and applied it uniformly across `correct_classification`, `run_extraction`, and `reclassify_document`.
- **Verification:** `TestPoliciesAndDocumentsWhiteBox::test_documents_db_fallback_extract_reclassify_and_validate_routes` passes (`PASS` after re-classification + validation).

### Defect 2: 24 Existing Tests Not Self-Contained Outside CI (`OPENROUTER_API_KEY` Env Dependency)
- **Affected Files:**
  - [`backend/tests/test_upload.py`](file:///c:/Users/arshr/Documents/Kagaz/backend/tests/test_upload.py)
  - [`backend/tests/test_qa07_upload.py`](file:///c:/Users/arshr/Documents/Kagaz/backend/tests/test_qa07_upload.py)
  - [`backend/tests/test_db03_persistence_integration.py`](file:///c:/Users/arshr/Documents/Kagaz/backend/tests/test_db03_persistence_integration.py)
  - [`backend/tests/test_document_audit_history.py`](file:///c:/Users/arshr/Documents/Kagaz/backend/tests/test_document_audit_history.py)
- **Root Cause:** `services/upload.py` checks `classification_is_configured()` before calling `classify_document()`. Those four test suites monkeypatched `classify_document` without setting `OPENROUTER_API_KEY`, so local `pytest` runs skipped classification (failing 24 tests) whereas GitHub Actions CI happened to pass only because `.github/workflows/ci.yml` injects `OPENROUTER_API_KEY="dummy-key-for-ci"`.
- **Fix:** Added `monkeypatch.setenv("OPENROUTER_API_KEY", "test-openrouter-key")` inside the mocked classification fixtures/tests in all four files.
- **Verification:** All 24 previously failing tests pass locally without external environment variables (`0 failed`).

---

## 4. White-Box Testing Techniques & Added Test Suites

New test suites added:
- [`backend/tests/test_qa17_services_whitebox.py`](file:///c:/Users/arshr/Documents/Kagaz/backend/tests/test_qa17_services_whitebox.py) (**27 tests**)
- [`backend/tests/test_qa17_api_whitebox.py`](file:///c:/Users/arshr/Documents/Kagaz/backend/tests/test_qa17_api_whitebox.py) (**8 tests**)

| Target Area | White-Box Techniques Applied | Paths & Branches Verified |
|---|---|---|
| **Auth, RBAC & Multi-Tenant Onboarding** (`api/auth.py`, `app/core/permissions.py`) | Branch coverage, fault injection, equivalence partitioning | Cached vs HTTP Supabase lookup, `httpx.ConnectError` -> 503, malformed token JSON -> 401, blank `organization_id` -> 403, self-service org creation (401/403/409/201), invite redemption (401/403/400/409/200), non-collection permission checks |
| **Document Upload, Limits & Routes** (`api/documents.py`, `api/upload_limit.py`, `services/upload.py`) | Boundary value analysis, streaming chunk counting, rollback testing | Invalid `Content-Length` fallback to chunk counter (`413 FILE_TOO_LARGE`), DB fallback when metadata JSON absent, extraction failure writing `EXTRACTION_FAILED` audit event, auto-classify on unknown category, `storage.store` & `save_metadata` `OSError` rollback even if cleanup `delete` throws |
| **OCR & Structured Extraction** (`services/ocr.py`, `services/structured_extraction.py`) | Decision/branch coverage, boundary testing, malformed input fuzzing | Corrupted PDF (`PdfReadError`), `_PDF2IMAGE_AVAILABLE=False`, `_PADDLE_AVAILABLE=False`, `MAX_OCR_PDF_PAGES` limit exceeded, empty `convert_from_path` result, `_get_ocr()` singleton, malformed Paddle tuples, European comma decimal (`1234,56`), invalid confidence coercion, empty/non-dict LLM choices, fenced JSON parsing |
| **Validation, Workflow & Notifications** (`services/validation.py`, `services/audit.py`, `services/notification.py`) | Guard condition coverage, concurrency/integrity fault injection | Blank `organization_id` -> `ValueError`, cross-org `Policy`/`Document` -> `PermissionError`, preserving `IN_REVIEW` metadata status, audit secret redaction (`Bearer`) & recursive depth truncation (`[TRUNCATED]`), notification `commit=False`, `IntegrityError` idempotency fallback, `notify(db=None)` |
| **Persistence, CRUD, Cache & Startup** (`app/crud/*`, `app/db/session.py`, `services/token_cache.py`, `services/document_metadata.py`, `main.py`) | State/branch coverage, fake Redis & mock DB failure injection | `get_db()` (`SessionLocal=None`, instantiation error, `SELECT 1` failure + close, normal yield), `fakeredis` token cache + Redis outage resilience, S3 metadata DB-raise vs local rollback, production startup env/CORS HTTPS enforcement & `ENABLE_API_DOCS=true` |
| **Readiness Health & 503 Guards** (`api/health.py`, `app/api/routes/*`) | Probe mocking, dependency failure matrix | `/api/health/ready` (`200` when DB/Redis/S3/Supabase healthy vs `503` breakdown when probes fail), `503 DATABASE_UNAVAILABLE` across `validate-policy`, `assistant`, `notifications`, `policies/versions`, `policies/retry`, and `admin/invites` |

---

## 5. Final Statement and Branch Coverage by Module

Measured via `pytest-cov` (`branch = True`, total: **5,627 statements / 361 missed**, **1,320 branches / 155 partial**, **91.91% combined**):

| Module | Statements | Missed | Branches | Partial Br | Combined Cover % |
|---|---:|---:|---:|---:|---:|
| `api/auth.py` | 246 | 23 | 86 | 9 | 90.36% |
| `api/documents.py` | 422 | 51 | 104 | 25 | 84.79% |
| `api/health.py` | 42 | 0 | 6 | 0 | 100.00% |
| `api/policies.py` | 47 | 4 | 8 | 0 | 89.09% |
| `api/upload_limit.py` | 38 | 0 | 10 | 1 | 97.92% |
| `app/api/routes/admin.py` | 156 | 5 | 40 | 6 | 94.39% |
| `app/api/routes/assistant.py` | 22 | 0 | 2 | 0 | 100.00% |
| `app/api/routes/documents.py` | 16 | 0 | 2 | 0 | 100.00% |
| `app/api/routes/notifications.py` | 37 | 0 | 4 | 0 | 100.00% |
| `app/api/routes/policies.py` | 155 | 12 | 44 | 8 | 89.95% |
| `app/api/routes/policy_validation.py` | 20 | 1 | 6 | 1 | 92.31% |
| `app/api/routes/workflow.py` | 86 | 0 | 4 | 0 | 100.00% |
| `app/core/permissions.py` | 52 | 0 | 4 | 0 | 100.00% |
| `app/crud/document.py` | 37 | 0 | 14 | 6 | 88.24% |
| `app/crud/extraction.py` | 56 | 3 | 14 | 0 | 95.71% |
| `app/crud/membership.py` | 22 | 3 | 0 | 0 | 86.36% |
| `app/crud/organization.py` | 26 | 3 | 2 | 0 | 89.29% |
| `app/crud/policy.py` | 66 | 0 | 24 | 1 | 98.89% |
| `app/crud/user.py` | 35 | 3 | 6 | 1 | 90.24% |
| `app/crud/validation.py` | 25 | 0 | 4 | 0 | 100.00% |
| `app/db/base.py` | 2 | 0 | 0 | 0 | 100.00% |
| `app/db/seed.py` | 88 | 10 | 30 | 15 | 78.81% |
| `app/db/seed_demo.py` | 45 | 45 | 14 | 0 | 0.00% |
| `app/db/session.py` | 39 | 7 | 4 | 1 | 81.40% |
| `app/models/*` (10 files) | 340 | 18 | 8 | 0 | 94.83% |
| `app/schemas/*` (11 files) | 572 | 0 | 28 | 0 | 100.00% |
| `main.py` | 47 | 0 | 6 | 0 | 100.00% |
| `scripts/reindex_policies.py` | 15 | 15 | 8 | 0 | 0.00% |
| `services/assistant.py` | 241 | 35 | 82 | 15 | 82.66% |
| `services/audit.py` | 79 | 4 | 34 | 1 | 95.58% |
| `services/classification.py` | 80 | 1 | 26 | 3 | 96.23% |
| `services/document_access.py` | 12 | 0 | 6 | 0 | 100.00% |
| `services/document_metadata.py` | 43 | 0 | 14 | 1 | 98.25% |
| `services/document_types.py` | 34 | 0 | 18 | 0 | 100.00% |
| `services/embeddings.py` | 42 | 1 | 10 | 0 | 98.08% |
| `services/extraction.py` | 47 | 2 | 6 | 0 | 96.23% |
| `services/extraction_persistence.py` | 38 | 4 | 14 | 0 | 92.31% |
| `services/gemini_http.py` | 33 | 3 | 8 | 1 | 90.24% |
| `services/identity_cache.py` | 63 | 5 | 14 | 0 | 93.51% |
| `services/llm.py` | 26 | 0 | 4 | 0 | 100.00% |
| `services/notification.py` | 111 | 3 | 54 | 9 | 92.73% |
| `services/ocr.py` | 119 | 2 | 32 | 1 | 98.01% |
| `services/password.py` | 43 | 0 | 10 | 0 | 100.00% |
| `services/policy_chunking.py` | 183 | 2 | 62 | 4 | 97.55% |
| `services/policy_ingestion.py` | 117 | 13 | 32 | 5 | 87.92% |
| `services/policy_retrieval.py` | 143 | 27 | 34 | 1 | 78.53% |
| `services/policy_text.py` | 108 | 9 | 38 | 6 | 89.73% |
| `services/policy_validation.py` | 223 | 2 | 74 | 1 | 98.99% |
| `services/policy_visibility.py` | 21 | 0 | 6 | 1 | 96.30% |
| `services/structured_extraction.py` | 122 | 2 | 52 | 5 | 95.98% |
| `services/token_cache.py` | 34 | 0 | 6 | 1 | 97.50% |
| `services/upload.py` | 187 | 10 | 50 | 4 | 94.09% |
| `services/validation.py` | 91 | 5 | 42 | 3 | 93.98% |
| `services/workflow.py` | 375 | 25 | 96 | 18 | 90.45% |
| `storage/document_storage.py` | 29 | 0 | 4 | 0 | 100.00% |
| `storage/s3_document_storage.py` | 15 | 0 | 2 | 0 | 100.00% |
| `storage/s3_policy_storage.py` | 45 | 0 | 8 | 1 | 98.11% |
| **TOTAL** | **5,627** | **361** | **1,320** | **155** | **91.91%** |

---

## 6. Documented Skipped, `xfail`, Excluded & Uncovered Code

### Skipped Tests (25 total — every item documented)
1. **Obsolete self-issued JWT tests (3 skipped):**
   - `tests/integration/test_document_error_flow.py::TestAuthErrors::test_forged_signature_returns_401`
   - `tests/test_upload.py::test_rejects_wrong_signature`
   - `tests/test_upload.py::test_missing_secret_fails_closed`
   - **Reason:** Authentication moved to Supabase Auth (`_supabase_user_from_token`); local HS256 `JWT_SECRET` signing/verification no longer exists in the application.
2. **PostgreSQL & pgvector integration tests (12 skipped):**
   - `tests/test_qa09_document_persistence.py` (3 tests — gated on `QA09_TEST_DATABASE_URL`, exercises PostgreSQL `metadata_json` & row behavior).
   - `tests/test_qa10_policy_retrieval.py` (5 tests — gated on `QA10_TEST_DATABASE_URL` with PostgreSQL + `pgvector` `<=>` cosine distance).
   - `tests/test_qa10_policy_retrieval_types.py` (4 tests — gated on `QA10_TEST_DATABASE_URL` with PostgreSQL + `pgvector`).
   - **Reason:** SQLite lacks the `pgvector` extension, and local Windows ARM64 does not run a local PostgreSQL+pgvector service (nor publish a `psycopg2-binary` wheel without `pg_config`).
3. **Real OCR engine / Poppler rendering tests (10 skipped):**
   - `tests/test_qa07_upload.py::test_real_ocr_extracts_fixture_invoice` (4 parametrized cases — gated on `QA07_REAL_OCR=1`).
   - `tests/test_qa07_upload.py::test_real_document_text_matches_expected_invoice` (3 cases) & `test_upload_passes_real_extracted_text_to_classifier` (3 cases) — skipped when `rapidocr_onnxruntime` / `paddleocr` / Poppler are absent in the local environment.

### Expected Failures (`xfail`, 2 total)
- `tests/test_qa07_upload.py::test_truncated_image_with_valid_signature_is_rejected[truncated.png / truncated.jpg]` — marked `strict=True` documenting a known upload-validation limit (`_validate_image` checks PNG/JPEG magic headers rather than decoding full pixel streams with `PIL.Image.verify()`).

### Uncovered Code & Unresolved Limitations (361 missed statements / 201 missed branches)
- **`services/policy_retrieval.py` (`78.53%`, lines 157–175, 194, 301–314) & `services/assistant.py` (`82.66%`):** Vector similarity (`cosine_distance` via `pgvector`) and multi-query subset ranking paths only execute when `QA10_TEST_DATABASE_URL` points to PostgreSQL with `pgvector`.
- **`app/db/seed_demo.py` (`0%`, 45 lines) & `scripts/reindex_policies.py` (`0%`, 15 lines):** Standalone CLI scripts intentionally excluded from production/automated test execution (`docs/deployment.md` warns against running `seed_demo` outside manual dev setup).
- **Model `__repr__` & `except ImportError` dual-import shims (~40 lines across `app/models/*`, `app/crud/*`, `services/extraction.py`):** Fallback relative/package import guards (`from app...` vs `from backend.app...`) and debug `__repr__` strings.
- **PostgreSQL engine initialization (`app/db/session.py`, lines 18–23, 35–42):** `create_engine("postgresql+psycopg2://...")` requires `psycopg2` at import time; local Windows ARM64 hits the `except Exception` fallback (`engine = None`).
- **Residual defensive `except Exception` & rare concurrency branches (`services/workflow.py`, `api/documents.py`, `services/policy_ingestion.py`):** Best-effort sidecar sync failures and `sqlalchemy` rollback catches when DB drivers raise mid-commit.
