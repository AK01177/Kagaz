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
