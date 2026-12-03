@'
# QA-13: End-to-End Acceptance Test Guide

## 1. Objective

Verify Kagaz's critical user journeys across document submission, policy validation,
review, approval, resubmission, and organization-level access control.

This guide reuses the existing project fixtures and sample documents. It does not
claim that every manual scenario has already passed.

## 2. Demo environment

The demo seeding script is:

`backend/app/db/seed_demo.py`

Run it from the backend directory:

`python -m app.db.seed_demo`

The script creates two organizations:

- Kagaz Demo (`kagaz-demo`)
- Kagaz Demo Two (`kagaz-demo-two`)

It defines the following demo identities:

| Email | Role | Organization |
|---|---|---|
| demo.sysadmin@kagaz-demo.test | System Admin | Kagaz Demo |
| demo.orgadmin@kagaz-demo.test | Org Admin | Kagaz Demo |
| demo.reviewer@kagaz-demo.test | Reviewer | Kagaz Demo |
| demo.approver@kagaz-demo.test | Approver | Kagaz Demo |
| demo.submitter@kagaz-demo.test | Submitter | Kagaz Demo |
| demo.submitter2@kagaz-demo.test | Submitter | Kagaz Demo |
| demo.multi@kagaz-demo.test | Submitter | Kagaz Demo |
| demo.multi@kagaz-demo.test | Reviewer | Kagaz Demo Two |
| demo.other@kagaz-demo.test | Submitter | Kagaz Demo Two |

The script uses a shared, hardcoded demo-only password. Obtain it from the
source script when setting up a disposable demo environment. Never use these
accounts or credentials in production.

### Prerequisites and safety

- Configure `backend/.env` using `backend/.env.example` as a template.
- Set `DATABASE_URL` to a disposable development database.
- Configure `SUPABASE_URL` and `SUPABASE_ANON_KEY` for a test Supabase project.
- Confirm the Supabase signup/email-confirmation configuration supports the demo setup.
- The script calls Supabase signup and writes organizations, users, and memberships
  to the configured database.
- Review the target database before running the script.
- Do not run `python -m app.db.seed_demo` in production.
- The script prints Supabase HTTP status codes; check them and verify sign-in before
  treating the demo accounts as ready.
- The script's database seeding is designed to avoid duplicate organizations and
  memberships, but Supabase signup may return an error for an existing account.

The current developer environment did not have a `backend/.env` file configured.
Live demo-account creation has therefore not been verified as part of this guide.

## 3. Sample datasets

### Basic samples

The `sample/` directory contains:

- Academic documents: `academic_1.pdf`, `academic_2.pdf`
- Contracts: `contract_1.pdf`, `contract_2.pdf`
- HR forms: `hr_form_1.pdf`, `hr_form_2.pdf`
- Invoices: `invoice_1.pdf`, `invoice_2.pdf`
- Other documents: `other_1.pdf`, `other_2.pdf`
- Resume: `resume_1.pdf`

### Manual acceptance pack

Location: `sample/manual_test/`

Policy:
`policies/Meridian_Policy_Manual_v4.2.pdf`

The manual pack contains ten document scenarios:

| # | Document | Expected outcome in manual guide |
|---|---|---|
| 01 | Clean invoice, $734.40 | PASS |
| 02 | Invoice over reviewer limit, $18,640 | FLAG |
| 03 | Unapproved vendor and personal electronics | FAIL |
| 04 | Foreign currency invoice | FLAG |
| 05 | Alcohol and future invoice date | FAIL |
| 06 | Blurry/skewed invoice photograph | NEEDS HUMAN REVIEW, depending on OCR confidence |
| 07 | Handwritten receipt | NEEDS HUMAN REVIEW / FLAG |
| 08 | Scan missing supplier and invoice number | MISSING INFORMATION / NEEDS HUMAN REVIEW |
| 09 | Duplicate of document 01 | Expected FAIL if duplicate detection is implemented |
| 10 | Expired invoice date and hidden instruction | FAIL + injection flagged |

Important limitations from the existing manual guide:

- Document 09 has no code-level duplicate check. The guide says the system may
  only mention the duplicate through the LLM. Treat a passing result as a gap.
- OCR confidence for document 06 depends on the actual OCR result.
- Real confidence values depend on OCR and LLM execution.
- The manual guide assumes a submission date of 2 December 2026 for date-sensitive
  policy rules.

Suggested execution order:

1. Upload and index the Meridian policy manual.
2. Submit document 01 before document 09.
3. Submit documents 02-05.
4. Submit documents 06-08.
5. Submit document 10.

## 4. Acceptance scenarios

### Scenario A: Happy path

Expected journey:

1. Submitter uploads a valid document.
2. The document is extracted and classified.
3. The submitter submits it for review.
4. A reviewer claims and reviews the document.
5. The reviewer forwards it for approval.
6. An approver approves it.
7. Audit history and workflow records are persisted.

Existing coverage:
`tests/integration/test_qa12_workflow_lifecycle.py`

The existing QA-12 test
`test_full_upload_submit_assign_review_approve_lifecycle`
already exercises the database-backed lifecycle with AI providers stubbed.

### Scenario B: Incomplete or flagged document

Expected behavior:

1. Submit a document with missing or uncertain information.
2. Run policy validation.
3. Verify that missing information or low-confidence findings are represented.
4. Verify that the document is routed for human review where required.
5. Verify that it is not silently treated as approved.

Existing coverage:
`tests/test_qa11_policy_validation.py`

The QA-11 evaluation dataset includes missing fields, empty extraction,
conflicting findings, ambiguous confidence, low extraction confidence,
and other cases requiring human review.

The QA-13 test `test_qa13_full_upload_policy_validation_and_approval_acceptance`
now verifies the combined journey:

1. Upload a real PDF through the document intake API.
2. Verify financial classification and persisted structured extraction.
3. Submit the document and assign a reviewer.
4. Validate the same uploaded document against the active $500 policy.
5. Verify that the $740 invoice produces a FAIL finding with the correct policy source.
6. Verify that the finding and validation run are persisted.
7. Record the policy exception in a review comment and forward it for human approval.
8. Complete the explicit approval workflow and verify audit history.
9. Verify that a reviewer from another organization receives 404 when attempting
   to validate the document.

The test uses deterministic external AI and SQLite vector-ranking boundaries.
The real upload, validation, policy-scope, workflow, and persistence paths remain active.

This is deterministic integration coverage; it does not establish the outcome
of every manual sample-pack scenario or a live external AI evaluation.

### Scenario C: Request changes and resubmission

Expected behavior:

1. Reviewer requests changes with a reason.
2. Submitter resubmits the document.
3. The workflow records the new revision.
4. Review and approval continue.
5. Previous transitions and comments remain available in history.

Existing coverage:
`tests/integration/test_qa12_workflow_lifecycle.py`

The test
`test_multi_cycle_request_changes_and_resubmission_preserves_history`
covers multiple revision cycles and history preservation.

### Scenario D: Cross-organization access denial

Expected behavior:

1. Create or use users belonging to two different organizations.
2. Authenticate as a user in organization A.
3. Attempt to access organization B's document and workflow resources.
4. Verify that access is denied and no cross-organization data is disclosed.

Existing coverage:
`tests/test_tenant_isolation.py`

This test suite covers document routes, extraction, classification, policy
validation, workflow, notifications, audit history, and related tenant-scoped
operations.

The QA-13 integrated acceptance test also verifies that a reviewer from
the second organization cannot validate the uploaded document from the first
organization. Existing QA-11 and QA-12 tests provide additional policy and
workflow tenant-isolation coverage.
## 5. Test execution

Run the QA-13 acceptance test from the backend directory:

```powershell
python -m pytest tests/integration/test_qa13_end_to_end_acceptance.py -v
```

Run the focused regression tests:

```powershell
python -m pytest tests/test_tenant_isolation.py tests/integration/test_qa12_workflow_lifecycle.py tests/integration/test_qa13_end_to_end_acceptance.py -v
```

Run the complete integration test suite:

```powershell
python -m pytest tests/integration -v
```

### Recorded QA-13 verification results

| Verification | Result |
|---|---|
| QA-13 end-to-end acceptance test | Passed |
| Focused regression tests | 14 passed |
| Complete integration test suite | 139 passed, 1 skipped |

The skipped test relates to Supabase authentication and self-issued JWT signatures. An existing Pydantic V1-style `@validator` deprecation warning was also reported.

These results represent local automated test execution. They do not constitute a live Supabase demo-account creation or verification of all 10 manual sample-pack scenarios.


