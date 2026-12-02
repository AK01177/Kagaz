# QA-15 Nonfunctional test report

**Date:** 2 December 2026  
**Site:** https://kagaz-tawny.vercel.app  
**Workspaces used:** Test and Gamma ltd  
**Roles used:** Submitter, Reviewer and Approver

This report covers the checks completed for [issue #192](https://github.com/AK01177/Kagaz/issues/192). Some checks were done manually before screenshots were saved. Those results are recorded as manual checks; the evidence column shows what is available.

## Results

| Test | What was checked | Result | Evidence |
| --- | --- | --- | --- |
| PERF-01 | Document list speed with 13 files in the Test workspace. | **Pass.** 20 of 21 requests finished within 2 seconds (95.24%). The slowest took 2.10 seconds. | [Network capture](evidence/perf01-documents-network.png), [timings](evidence/perf01-documents-timings.csv). |
| PERF-02 | Time taken to accept a PDF upload. | **Fail.** One upload request took about 1 minute, over the 3-second target. | [Upload request](evidence/perf02-post-documents-network.png). |
| SEC-01 | Access to document pages and account data while signed out. | **Pass.** The page redirected to sign-in. Protected requests returned `UNAUTHENTICATED` and no account or document data. | Manual check; HTTP status was not captured. |
| SEC-02 | Access by role. | **Pass.** Submitter was denied the Reviewer page; Reviewer was denied the Approver page; Approver could open the Approval Ledger. | Manual checks. |
| SEC-03 | Access to a Test-workspace document while signed into Gamma ltd. | **Pass.** The document page showed “Document Not Found” and did not show its contents. | [Denial screen](evidence/sec03-cross-org-document-denied.png). |
| SEC-04 | HTTPS in the public website. | **Pass for the browser check.** The page and observed assets used HTTPS. The server's private connections were not checked. | Manual browser check. |
| SEC-06 | Valid and invalid document uploads. | **Pass.** Valid files appeared in My Files. Unsupported, empty, oversized and unreadable files showed clear errors without adding a new record in the checks shown. | [Unreadable PDF](evidence/sec06-unreadable-pdf-rejected.png), [empty file](evidence/sec06-empty-file-rejected.png); other cases checked manually. |
| USE-01 | Upload progress and error messages. | **Partial.** File errors were clear. A document page remained on “Loading Document Record...” during one check. | Manual check. |
| USE-03 | Keyboard access to important controls. | **Pass.** Tab moved through the important buttons with visible focus. | Manual check; no screenshot saved. |
| AUD-01 | History of the completed Gamma ltd invoice. | **Pass.** Eight entries covered upload, classification, extraction, submission, reviewer assignment, submission for approval, approval and policy validation. Actors and times were shown. | [Start of trail](evidence/aud01-audit-trail.png), [submission](evidence/aud01-submit-and-assignment.png), [approval](evidence/aud01-approval-and-validation.png), [approved document](evidence/aud01-approved-overview.png). |
| OBS-02 | Status shown on document and workflow pages. | **Pass.** The Reviewer queue showed `SUBMITTED`; the completed invoice showed `APPROVED`. | Manual check; approved document screenshot above. |

## Checks still open

| Test | What is needed |
| --- | --- |
| REL-01 | A safe test environment where one OCR or classification job can be made to fail while another runs. |
| REL-02 | A safe test environment and a temporary provider failure to check retry and recovery. |
| REL-03 | Permission to restart the test server and compare saved documents, decisions and history before and after. |
| REL-04 | A safe test environment for an AI or storage failure. |
| AUD-02 | A controlled attempt by an ordinary account to change or delete an audit entry. |
| OBS-01 | Access to server logs to check recorded events and sensitive-data handling. |
| OBS-03 | A controlled failure and its server logs. The invalid-file messages have already been checked. |

The larger planned PERF-01 workload, response codes for rejected uploads, and private database/storage TLS checks were not captured in this run. These do not change the observed results above, but they are needed for full coverage.

## Follow-up

- **PERF-02:** Accept and acknowledge the upload before lengthy extraction work, then retest the 3-second target.
- **USE-01:** Check why the Reviewer document page stayed on “Loading Document Record...”.
- Run the open reliability and log checks only in a test environment with the required access.

