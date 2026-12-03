# QA-16: Mutation Testing Reproduction Guide

## 1. Overview

This guide documents how to reproduce the targeted backend mutation-testing setup used for QA-16.

The configuration is maintained in `backend/setup.cfg`.

## 2. Environment

The verified environment used for this exercise:

- Python 3.13.3
- pytest 9.1.1
- mutmut 3.10.0
- Windows
- PowerShell

The follow-up hardening runs (section 5.2) were repeated on Python 3.12.8, pytest 9.1.1, mutmut 3.10.0, Windows 11, with up to 22 CPU cores available.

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

### Hardening tests added after the baseline

Additional tests were written to kill surviving mutants. They call the service functions directly against an in-memory SQLite database with OCR and AI stubbed, so they need no HTTP server, API keys or OCR dependencies.

| File | Target |
|---|---|
| `backend/tests/test_qa16_organization_crud.py` | `app/crud/organization.py` |
| `backend/tests/test_qa16_permissions_unit.py` | `app/core/permissions.py` |
| `backend/tests/qa16/test_workflow_guards.py` | workflow guards and helpers |
| `backend/tests/qa16/test_workflow_actions.py` | submit, assign, request changes, resubmit, approve/reject |
| `backend/tests/qa16/test_workflow_reads.py` | queues, review detail, comments, audit trail |
| `backend/tests/qa16/test_upload_service.py` | `services/upload.py` |

`backend/tests/qa16/workflow_world.py` holds the shared fixtures. All files are listed in `backend/setup.cfg`.

Run them on their own (about 20 seconds):

```powershell
python -m pytest tests/qa16 tests/test_qa16_organization_crud.py tests/test_qa16_permissions_unit.py -q
```

Expected result: 768 passed.

## 5. Run Mutation Testing

### 5.1 Full run

From the backend directory:

```powershell
mutmut run
```

To limit concurrent child processes:

```powershell
mutmut run --max-children 2
```

The configuration restricts mutation generation to the selected critical backend modules and uses the selected pytest suite.

> **Windows:** start mutmut with the `mutmut` command, not `python -m mutmut`. The `-m` form breaks `spawn` pickling and fails with "A worker process died unexpectedly", which looks like an out-of-memory error but is not.

### 5.2 Per-module runs with the fast tests

The full test selection includes the older HTTP integration tests. Each surviving mutant has to run all of them, which made the full run extremely slow on `services/workflow.py`. For the follow-up measurements, each module was run separately against only the fast `tests/qa16` suite:

1. In `backend/setup.cfg`, temporarily reduce `pytest_add_cli_args_test_selection` to the one or three relevant `tests/qa16/...` files (keep the `-k` line). Keep a copy of the full file to restore afterwards.
2. Clear the cache and run one module:

```powershell
Remove-Item -Recurse -Force .mutmut-cache -ErrorAction SilentlyContinue
mutmut run --max-children 10 "services.workflow*"
mutmut results --all true
```

Use `"services.upload*"`, `"app.crud.organization*"` or `"app.core.permissions*"` for the other modules.

3. Restore the full `setup.cfg` and delete `.mutmut-cache` when finished.

A module measured this way is measured against the new fast tests only. The older tests can only add kills, so the score is a lower bound.

Do not use `# pragma: no mutate` to raise a score. The marker excludes every mutant on the line, including genuine ones.

### 5.3 Timeouts caused by load

With many workers (14 were used) a mutant can exceed mutmut's time limit only because the machine is busy, even when it would be killed instantly. After the run, collect the timed-out mutants and rerun just those with fewer workers:

```powershell
mutmut results --all true | Select-String ": timeout" | ForEach-Object { ($_ -split ":")[0].Trim() } > timeouts.txt
mutmut run --max-children 5 (Get-Content timeouts.txt)
```

In the follow-up run all 244 timeouts in `services/workflow.py` resolved to killed or survived this way. Delete `timeouts.txt` afterwards.

## 6. Inspect and Export Results

Inspect mutation results:

```powershell
mutmut results
```

Export the complete result listing:

```powershell
mutmut results --all true > mutation-results.txt
```

The exported file is retained as QA-16 raw evidence.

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

### Follow-up run

After the hardening tests were added, the four target modules were re-measured with the per-module procedure in section 5.2. Every mutant ended as killed or survived, with no timeouts, segfaults, suspicious or unchecked mutants left. The combined score rose from 55.0% to 88.5%. See `mutation-test-report.md`, section 10, for the per-module numbers.

Known limits of that run:

- `backend/mutation-results.txt` is still the original baseline export and was not regenerated. Regenerating it needs one clean run of all four modules together.
- `services/workflow.py` and `services/upload.py` were measured against the new fast tests only (lower bounds).
- The surviving mutants in those two modules have not all been individually reviewed.
- The laptop must stay awake during a run. Sleep suspends mutmut and can leave the cache in a bad state; if that happens, rerun the same `mutmut run` command, which resumes from the mutants already checked.

## 10. Related Evidence

- `backend/setup.cfg` — mutation-testing configuration
- `backend/mutation-results.txt` — exported baseline mutation results
- `backend/tests/qa16/` and `backend/tests/test_qa16_*.py` — hardening tests added after the baseline
- `docs/testing/mutation-test-report.md` — detailed results and analysis (section 10 covers the follow-up)
- `docs/testing/qa16-verification.md` — baseline and post-change test verification