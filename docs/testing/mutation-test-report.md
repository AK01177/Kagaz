# QA-16: Backend Mutation Testing Report

## 1. Objective

Evaluate whether the backend test suite detects small defects in critical backend logic.

The mutation-testing scope covers:

- Upload validation
- Permission and role enforcement
- Workflow authorization and transitions
- Organization-related CRUD logic

## 2. Environment

| Component | Version / Configuration |
|---|---|
| Python | 3.13.3 |
| pytest | 9.1.1 |
| mutmut | 3.10.0 |
| Operating system | Windows |
| Process isolation | spawn |

## 3. Mutation Testing Configuration

The configuration is maintained in `backend/setup.cfg`.

Source paths:

- `services`
- `app`

Target modules:

- `services/upload.py`
- `app/core/permissions.py`
- `services/workflow.py`
- `app/crud/organization.py`

The selected test suite includes upload, role-permission, RBAC security, workflow state-machine, workflow-permission, and workflow-transition tests.

Some tests dependent on external classification/API services were excluded to obtain a reproducible baseline.

## 4. Baseline Test Results

The selected test suite was executed before mutation testing.

| Result | Count |
|---|---:|
| Passed | 148 |
| Skipped | 7 |
| Deselected | 27 |
| Expected failures | 2 |
| Warnings | 1 |

The baseline completed successfully.

## 5. Mutation Results

The exported mutation-results file contains 2,666 mutant entries.

| Mutation status | Count |
|---|---:|
| Killed | 1,205 |
| Survived | 986 |
| Timed out | 127 |
| No tests | 97 |
| Suspicious | 60 |
| Not checked | 175 |
| Segfault | 16 |
| **Total** | **2,666** |

### Observed mutation score

The observed score is calculated using killed and survived mutants:

Mutation score = Killed / (Killed + Survived) × 100

= 1,205 / (1,205 + 986) × 100

= **55.0%**

This score excludes mutants that timed out, had no tests, were suspicious, were not checked, or encountered segmentation faults.

## 6. Mutation Analysis

A maximum of ten representative mutants was inspected.

Examples included:

- Changes to upload file-opening modes in image and PDF validation.
- Changes to workflow authorization identity checks.
- Changes to document-not-found error messages.
- Changes to submitter-ownership error codes and messages.

The upload validation mutants inspected were killed by the existing test suite.

Some error-message and error-code-only mutants were not checked in the exported results. They have not been classified as equivalent mutants.

### Identified test gap

The mutation:

`services.workflow.x__require_role__mutmut_7`

changed the fallback for a missing actor subject.

The original authorization logic rejects an actor whose subject is missing or blank. A regression test was added to verify that this behaviour is preserved.

The new parameterized test checks:

- Missing `sub` field
- Empty `sub` value
- Whitespace-only `sub` value

Each case verifies HTTP 403 and the `WORKFLOW_FORBIDDEN` error code.

The targeted mutation was subsequently killed after adding this regression test.

## 7. Post-change Test Verification

After adding the regression test, the selected test suite was executed again.

| Result | Before | After |
|---|---:|---:|
| Passed | 148 | 151 |
| Skipped | 7 | 7 |
| Deselected | 27 | 27 |
| Expected failures | 2 | 2 |
| Warnings | 1 | 1 |

The post-change result was:

**151 passed, 7 skipped, 27 deselected, 2 xfailed, 1 warning.**

The three additional passing cases correspond to the new parameterized actor-identity regression test.

## 8. Execution Limitations

The mutation run did not finish cleanly.

The execution encountered Windows memory and paging-file errors. Some mutants remained unchecked, and some produced segmentation faults or timeouts.

Therefore:

- The exported status counts are retained as observed evidence.
- The 55.0% score is an observed score for killed versus survived mutants, not a complete-suite success claim.
- Timed-out, suspicious, unchecked, and segmentation-fault mutants require separate investigation.
- Tool execution failures are not treated as evidence that the tests passed or failed to detect a defect.

## 9. Conclusion

The mutation-testing exercise evaluated the sensitivity of selected backend tests across upload validation, authorization, and workflow logic.

The existing tests killed many generated mutants, while surviving mutants highlighted areas for further review.

The most concrete improvement from this exercise was the addition of regression tests for missing and blank actor identities in workflow role enforcement.

The selected test suite passed after the improvement, increasing from 148 to 151 passing tests.

The mutation results also demonstrate that mutation testing must be interpreted alongside execution status: timeouts, unchecked mutants, suspicious results, and tool failures must not be mistaken for successful test detection.

## 10. Follow-up: Test Hardening Results

After the baseline run in section 5, additional tests were written to kill surviving mutants. No application source file was changed; every change is a test file or the mutmut test selection in `backend/setup.cfg`.

### New test files

| File | Target | Tests |
|---|---|---:|
| `backend/tests/test_qa16_organization_crud.py` | `app/crud/organization.py` | 30 |
| `backend/tests/test_qa16_permissions_unit.py` | `app/core/permissions.py` | 285 |
| `backend/tests/qa16/test_workflow_guards.py` | workflow guards and helpers | 62 |
| `backend/tests/qa16/test_workflow_actions.py` | submit, assign, request changes, resubmit, approve/reject | 164 |
| `backend/tests/qa16/test_workflow_reads.py` | queues, review detail, comments, audit trail | 105 |
| `backend/tests/qa16/test_upload_service.py` | `services/upload.py` | 122 |

All 768 tests in these files pass.

### Re-measured mutation results

| Module | Killed | Survived | Score (killed / (killed + survived)) | Baseline |
|---|---:|---:|---:|---:|
| `services/workflow.py` | 1,703 | 169 | **91.0%** | 57.1% |
| `app/crud/organization.py` + `app/core/permissions.py` | 64 | 6 | **91.4%** | 0 killed (no tests / unchecked) |
| `services/upload.py` | 600 | 132 | **82.0%** | 45.8% |
| **All four modules** | **2,367** | **307** | **88.5%** | 55.0% |

### How these were measured

- `organization.py` and `permissions.py` were run on their own with nothing excluded. All six survivors are equivalent mutants (for example a `"XXXX"` default for a blank role that can never match a real role, or `strip("XX-XX")` on text that is already lowercase).
- `workflow.py` was run against the new `tests/qa16` suite only, because running it with the older HTTP integration tests stalled the run. The older tests can only add kills, so 91.0% is a lower bound for that module.
- A first pass of `workflow.py` reported 244 timeouts. These were caused by running 14 workers at once. All 244 were rerun with 5 workers and each resolved to killed or survived, so no mutant in `workflow.py` is left unclassified.
- No `# pragma: no mutate` markers were used. An early attempt was reverted because the marker excludes every mutant on a line, which hid real mutants.

### Limitations

- `services/upload.py` and `services/workflow.py` were each measured against the new fast `tests/qa16` suites only, because running them with the older HTTP integration tests stalled the runs. The older tests can only add kills, so these two scores are lower bounds.
- Every mutant in all four modules ended as killed or survived: there are no timeouts, segfaults, suspicious or unchecked mutants left in the final runs. The strict score over all 2,674 mutants therefore equals the 88.5% above.
- `backend/mutation-results.txt` still holds the original baseline export and was not regenerated.
- The surviving mutants (169 in `workflow.py`, 132 in `upload.py`, 6 in `organization.py`/`permissions.py`) have not all been individually triaged. The 6 in `organization.py`/`permissions.py` are equivalent mutants. The largest groups in the other two are in `save_upload`, `_persist_to_db`, `get_document_review_detail` and `_commit_transition`.

### Next steps

1. Triage the remaining `workflow.py` and `upload.py` survivors, starting with `save_upload` and `get_document_review_detail`.
2. Do one clean full run of all four modules together and regenerate `mutation-results.txt`.
