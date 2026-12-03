# QA-16: Mutation Testing Reproduction Guide

## 1. Overview

This guide documents how to reproduce the targeted backend mutation-testing setup used for QA-16.

The configuration is maintained in `backend/setup.cfg`.

## Latest measured run

The targeted run on **3 December 2026** achieved a **mutation score of 85.79%**: 471 killed and 78 survived out of 552 selected mutants. Two timeouts and one suspicious result are excluded from the calculation. See the [current report](mutation-test-report.md) and [comparison evidence](mutation-improvement-results.json).

The latest verification used Python 3.12.10, pytest 9.2.0, and mutmut 3.10.0 on Windows. The versions below describe the original exercise.

## 2. Original environment

The verified environment used for this exercise:

- Python 3.13.3
- pytest 9.1.1
- mutmut 3.10.0
- Windows
- PowerShell

## 3. Install Dependencies

From the backend directory:

```powershell
python -m pip install "mutmut>=3.9,<4"
```

Verify the installation:

```powershell
python -m pytest --version
mutmut --version
```

## 4. Run the Selected Baseline Tests

Run the selected test suite using the same test selection configured for QA-16.

The selected test files cover upload validation, role permissions, RBAC security, workflow state-machine behaviour, workflow permissions, and workflow transitions.

The exact post-change test command and its recorded result are available in `qa16-verification.md`.

## 5. Run Mutation Testing

From the backend directory:

```powershell
mutmut run
```

To limit concurrent child processes:

```powershell
mutmut run --max-children 2
```

The configuration restricts mutation generation to the selected critical backend modules and uses the selected pytest suite.

## 6. Inspect and Export Results

### Reproduce the measured targeted selection

```powershell
mutmut run --max-children 2 `
    "app.core.permissions.*" `
    "app.crud.organization.*" `
    "services.workflow.x__require_role*" `
    "services.workflow.x__get_scoped_document*" `
    "services.workflow.x__validate_invalid_transition*" `
    "services.workflow.x__enforce_reassignment_rule*" `
    "services.workflow.x__sync_sidecar_metadata*" `
    "services.workflow.x__to_queue_item*" `
    "services.workflow.x__review_queue_query*" `
    "services.workflow.x__approval_queue_query*" `
    "services.workflow.x_add_review_comment*"
```

The recorded 85.79% result used the `Mutant_Update` checkout identified in the report. A rerun against a different source revision can produce a different score.

### Export evidence

Inspect mutation results:

```powershell
mutmut results
```

Export the complete result listing:

```powershell
mutmut results --all true > mutation-results.txt
```

The exported file is retained as QA-16 raw evidence.

Generated `.mutmut-cache/` and `mutants/` directories are ignored by Git. Archive the cache outside the repository when retaining a local copy; commit the tests, configuration, reports, and summarized evidence.

## 7. Targeted Mutation Verification

A specific mutation can be rerun using its mutant identifier.

Example:

```powershell
mutmut run services.workflow.x__require_role__mutmut_7
```

This targeted verification was used after adding the actor-identity regression test.

## 8. Understanding Mutation Statuses

| Status | Meaning |
|---|---|
| Killed | A test detected the introduced mutation |
| Survived | Tests did not detect the mutation |
| Timeout | Mutation execution exceeded the time limit |
| No tests | No selected test exercised the mutation |
| Suspicious | Tool classified the result as suspicious |
| Not checked | Mutation was not evaluated |
| Segfault | Mutation execution encountered a segmentation fault |

A surviving mutant is a candidate for test review, not automatic proof of a production defect.

## 9. Execution Limitations

The original mutation run encountered Windows memory and paging-file errors.

The exported results contain incomplete and unsuccessful execution statuses. The recorded mutation score therefore represents the observed killed-versus-survived ratio, not a complete successful mutation run.

For more reliable execution, reduce concurrent workers and monitor available system memory.

## 10. Related Evidence

- `backend/setup.cfg` — mutation-testing configuration
- `backend/mutation-results.txt` — exported mutation results
- `docs/testing/mutation-test-report.md` — detailed results and analysis
- `docs/testing/qa16-verification.md` — baseline and post-change test verification
