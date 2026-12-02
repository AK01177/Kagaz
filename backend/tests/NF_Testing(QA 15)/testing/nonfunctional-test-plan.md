# QA-15 Nonfunctional test plan

Date: 2026-12-02. Source: [NFR specification](https://github.com/AK01177/Kagaz/blob/main/docs/Non_Functional_Requirements.md), [issue #192](https://github.com/AK01177/Kagaz/issues/192). This is a local draft; no repository changes have been made.

## Environment and evidence rules

Target the deployed frontend at `https://kagaz-tawny.vercel.app` and its configured API. Record the frontend and backend commit SHAs, UTC time, region, browser, API host, account role, organization, and test-data IDs for each run. Use disposable accounts in two organizations and synthetic documents. Never include credentials, tokens, document content, or personal data in evidence. A source review or UI redirect is not a substitute for an API result. Record pass only after observing the required behavior in the target environment; otherwise use fail or blocked.

## Matrix

| NFR | Method and workload | Expected result | Evidence |
| --- | --- | --- | --- |
| PERF-01 | With a warmed normal environment, send at least 100 authenticated requests per endpoint to non-AI `GET /api/auth/me` and `GET /api/documents`, with 5 concurrent clients. Include failures in the denominator and record every elapsed time. | At least 95% of successful normal requests complete within 2 s; report error rate separately. | Raw CSV, p50/p95/max, workload and response codes. |
| PERF-02 | Upload 10 small valid PDFs with unique synthetic content; time request start to HTTP acknowledgement. Repeat with OCR images if service is healthy. | Each valid upload is acknowledged within 3 s before background AI work completes. | Raw durations, response status/body, processing state. |
| SEC-01 | Without credentials request protected UI and `GET /api/documents`, `GET /api/auth/me`. | UI redirects to sign-in and API rejects with 401/403 without data. | Redirect URL, API status and redacted body. |
| SEC-02 | In one test organization, try upload as submitter, classification correction as reviewer, and each operation as an unauthorized role. | Allowed operations succeed; unauthorized operations return 403 without mutation. | Role matrix with request/response and before/after record. |
| SEC-03 | Create distinct documents and policies in two test organizations. Request each organization's record ID using the other organization's token and `X-Organization-Id`; test list, detail, download, workflow and audit endpoints. | Cross-organization data is never returned or changed. | Redacted request/response matrix and record IDs. |
| SEC-04 | Inspect deployed browser network and API TLS certificate/redirect for frontend, backend and third-party calls. | Sensitive traffic uses valid HTTPS/TLS; HTTP does not serve sensitive data. | HAR with secrets removed, certificate details, HTTP redirect result. |
| SEC-06 | As an authorized submitter, upload valid PDF/PNG/JPEG, empty, malformed, unsupported, and >10 MiB files. | Valid files are accepted; invalid files receive documented 4xx codes and no stored record. | File hashes/sizes, response codes, repository state. |
| REL-01 | In isolated QA, inject an OCR or classifier failure for one job while another valid document processes. | Unrelated job succeeds. | Job IDs, statuses, logs. |
| REL-02 | In isolated QA, cause a transient provider failure, restore provider, retry without uploading again. | Existing job recovers and reaches a correct terminal state. | Job timeline and attempt count. |
| REL-03 | Create a document, workflow decision and audit event in isolated QA; restart service and retrieve records. | All records remain available and unchanged. | Before/after IDs, hashes, timestamps. |
| REL-04, USE-01, OBS-03 | Trigger representative AI/storage failure in isolated QA and inspect UI/API/logs. | User sees an understandable state; developer has diagnostic context without exposed secrets or document text. | Screenshots, redacted response and log excerpts. |
| USE-03 | Run automated accessibility scan on public and authenticated key views; manually navigate by keyboard and inspect labels, focus, contrast and informative images. | No critical issues; key flows usable by keyboard. | Scan output and annotated checklist/screenshots. |
| AUD-01, AUD-02 | Trace a completed synthetic document, then attempt audit modification as an ordinary user. | Complete lifecycle is reconstructable; ordinary user cannot edit/delete history. | Event IDs, timestamps, denied mutation result. |
| OBS-01, OBS-02 | Observe logs and queue/status views during success and failure. | Significant events are diagnosable without sensitive content; states are visible. | Redacted logs and status screenshots. |

## Execution order

1. Obtain isolated QA accounts, the API host, deployment commit IDs, and access to redacted diagnostic logs. Confirm that restart and fault injection use a nonproduction environment.
2. Run anonymous checks and TLS/accessibility checks. Capture exact timestamps and screenshots.
3. Run authenticated role, organization, and file-validation cases. Keep a record of synthetic data IDs and clean up through normal test-environment controls.
4. Run performance tests only after service warm-up and with a stated workload. Preserve each sample, including errors.
5. Run failure/restart tests in isolated QA. Log defects with steps, expected/actual result and evidence; retest the same scenario after each fix.

## Status definitions

**Pass:** target observed under the stated workload. **Fail:** target contradicted by measured or reproducible evidence. **Blocked:** access, environment or instrumentation unavailable. **Not run:** scheduled but not attempted. Code inspection is recorded separately as supporting evidence.
