# QA-16: Test Verification Record

## 1. Purpose

Record the commands and results used to verify the selected backend test suite before and after the QA-16 regression-test improvement.

## 2. Focused Regression Test

**Command:**

```powershell
python -m pytest tests/test_workflow_state_machine.py -k "require_role_rejects_missing_or_empty_actor_subject" -v
```

**Result:**
- 3 passed
- 8 deselected
- 1 warning

The parameterized test verifies that `_require_role` rejects actors with:
- A missing `sub` field
- An empty `sub` value
- A whitespace-only `sub` value

Each case verifies HTTP 403 and the `WORKFLOW_FORBIDDEN` error code.

## 3. Targeted Mutation Verification

**Command:**

```powershell
mutmut run services.workflow.x__require_role__mutmut_7
```

The targeted mutant was killed after adding the regression test.

The mutation changes the fallback used when the actor subject is missing. The new test detects this change.

## 4. Selected Backend Test Suite

The following command was used for post-change verification:

```powershell
python -m pytest `
    tests/test_upload.py `
    tests/test_qa07_upload.py `
    tests/test_role_permissions.py `
    tests/security/test_rbac_permissions.py `
    tests/test_workflow_state_machine.py `
    tests/integration/test_qa12_workflow_permissions.py `
    tests/integration/test_qa12_workflow_transitions.py `
    -k "not persists_and_can_be_extracted and not correct_classification and not service_persists_file_and_metadata and not service_keeps_upload_when_classification_fails and not supported_upload_preserves_file_and_passes_text_to_classification and not empty_ocr_output and not extracted_text_can_be_consumed and not automatically_runs_and_persists_field_extraction and not upload_passes_real_extracted_text_to_classifier" `
    -q
```

**Post-change result:**
- 151 passed
- 7 skipped
- 27 deselected
- 2 xfailed
- 1 warning
- Runtime: 94.77 seconds

## 5. Baseline Comparison

| Metric | Baseline | Post-change |
|---|---:|---:|
| Passed | 148 | 151 |
| Skipped | 7 | 7 |
| Deselected | 27 | 27 |
| Expected failures | 2 | 2 |
| Warnings | 1 | 1 |

The three additional passing cases correspond to the new parameterized actor-identity regression test.

## 6. Verification Conclusion

The selected backend test suite passed after the QA-16 test improvement.

The targeted mutation that previously survived was killed after the regression test was introduced.

This record documents the focused verification performed. It does not claim that the entire mutation-testing run completed successfully.
## 7. Final Verification Run

The selected QA-16 test suite was executed again after the documentation and configuration commits.

**Final command result:**

- 151 passed
- 7 skipped
- 27 deselected
- 2 xfailed
- 1 warning
- Runtime: 94.66 seconds

The result matches the previously recorded post-change test result.

This confirms that the selected test suite remains passing at the time of final verification.