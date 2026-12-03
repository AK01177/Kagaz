# QA-16 Backend Mutation Testing Report

## Latest measured result

The mutation score is **85.79%** for the targeted QA-16 run completed on **3 December 2026**. The tests killed 471 mutants and 78 survived.

This measurement covers **552 selected mutants** from permission, organization CRUD, and workflow logic, out of 2,666 generated mutants. The measured checkout was `Mutant_Update` at `7f56e90` with the additional regression tests in the working tree.

| Result in the targeted run | Count |
| --- | ---: |
| Killed | 471 |
| Survived | 78 |
| Timed out | 2 |
| Suspicious | 1 |
| **Total selected** | **552** |

The score uses mutants with definitive killed or survived results:

```text
Mutation score = Killed / (Killed + Survived) x 100
               = 471 / (471 + 78) x 100
               = 85.79%
```

The two timeouts and one suspicious result are excluded from the denominator. The remaining 2,114 generated mutants were outside this rerun.

## Test improvements

The branch adds 58 regression cases in `backend/tests/test_mutation_regressions.py`, alongside stronger upload and workflow tests. Coverage includes:

- Explicit permission grants, malformed grants, and active-account authorization.
- Organization persistence, tenant lookup, slug normalization, and collisions.
- Queue status, assignment, classification, ordering, and tenant boundaries.
- Reviewer claims, handovers, resubmissions, and human approval decisions.
- Transition history, audit attribution, decision reasons, revisions, and transaction rollback.
- Review comments, document evidence, and metadata sidecar synchronization.
- Upload persistence, extraction metadata, validation errors, and cleanup after failures.

Compared with the saved cache, **156 previously surviving mutants were killed**. No previously killed mutant in the comparison survived the rerun.

For the same 382 mutants with definitive outcomes in both snapshots, the score increased from **40.58%** (155 killed, 227 survived) to **81.41%** (311 killed, 71 survived). The 85.79% headline also includes newly evaluated mutants.

## Test verification

| Selected test suite result | Count |
| --- | ---: |
| Passed | 268 |
| Failed | 0 |
| Skipped | 9 |
| Deselected by the existing mutation configuration | 27 |
| Expected failures | 2 |
| Warnings | 1 |

All 58 new regression cases passed. Runtime versions were Python 3.12.10, pytest 9.2.0, and mutmut 3.10.0 on Windows, using spawn process isolation and two mutation workers.

## Configuration and evidence

`backend/setup.cfg` retains the four mutation target modules:

- `services/upload.py`
- `services/workflow.py`
- `app/core/permissions.py`
- `app/crud/organization.py`

The latest rerun selected permission and organization mutants plus the workflow functions listed in the [reproduction guide](qa16-mutation-testing.md). Upload remains part of the configured scope and selected ordinary test suite.

The [machine-readable comparison](mutation-improvement-results.json) records the mutant IDs, before/after outcomes, test results, and calculation. Its conditional projection is separate from the measured targeted score.

The generated `.mutmut-cache/` is archived locally outside Git. The older `backend/mutation-results.txt` retains the earlier incomplete run, whose observed score was 55.0%; it is historical evidence for a different result set.

## Compatibility with main

The PR preserves the subsequent fixes on `main`, including shared reviewer queue visibility, policy-evidence visibility checks, and unchanged legacy actor identifiers. The ordinary selected suite passed again with the same counts after integration with `main` at `6435483`. The 85.79% mutation result belongs to the measured checkout identified above.
