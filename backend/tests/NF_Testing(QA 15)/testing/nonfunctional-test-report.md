# QA-15 Nonfunctional test report

**Date:** 2 December 2026  
**Site:** https://kagaz-tawny.vercel.app  
**Workspaces used:** Test and Gamma ltd  
**Roles used:** Submitter, Reviewer and Approver

This report covers the checks completed for [issue #192](https://github.com/AK01177/Kagaz/issues/192). Some checks were done manually before screenshots were saved. Those results are recorded as manual checks; the evidence column shows what is available.

## Results

| Test | What we did and what we looked for | Result | Evidence |
| --- | --- | --- | --- |
| PERF-01 | Signed in as Submitter in the Test workspace, opened **My Files** with 13 documents, and refreshed the list repeatedly. In Edge's **Network** panel, checked how long each of 21 document-list requests took. The target was at least 95% finishing within 2 seconds. | **Pass.** 20 of 21 requests finished within 2 seconds (95.24%). The slowest took 2.10 seconds. | [Network capture](evidence/perf01-documents-network.png), [timings](evidence/perf01-documents-timings.csv). |
| PERF-02 | Selected a valid PDF, clicked **Process & Extract**, and watched the upload request in Edge's **Network** panel. Checked the time until Kagaz accepted the file. The target was 3 seconds, even if text extraction continued afterward. | **Fail.** One upload request took about 1 minute, over the 3-second target. | [Upload request](evidence/perf02-post-documents-network.png). |
| SEC-01 | Signed out, then tried to open **My Files** and the protected document and account addresses directly in the browser. Checked that Kagaz required sign-in and did not show any private files or account details. | **Pass.** The page redirected to sign-in. Protected requests returned `UNAUTHENTICATED` and no account or document data. | Manual check; HTTP status was not captured. |
| SEC-02 | Used the Submitter, Reviewer, and Approver roles to open pages meant for another role. Checked that Kagaz blocked the wrong role and opened the Approval Ledger for the Approver. | **Pass.** Submitter was denied the Reviewer page; Reviewer was denied the Approver page; Approver could open the Approval Ledger. | Manual checks. |
| SEC-03 | While signed into **Gamma ltd**, pasted the link to a document from the **Test** workspace into the browser address bar. Checked whether its details or file became visible across organizations. | **Pass.** The document page showed “Document Not Found” and did not show its contents. | [Denial screen](evidence/sec03-cross-org-document-denied.png). |
| SEC-04 | Opened the public Kagaz site and checked that the address started with **https://**. Also checked that the page's visible resources loaded through HTTPS, so the browser connection was encrypted. | **Pass for the browser check.** The page and observed assets used HTTPS. The server's private connections were not checked. | Manual browser check. |
| SEC-06 | Uploaded normal PDF and image files, then tried a text file, an empty PDF, a file over 10 MB, and an unreadable PDF. Checked that usable files appeared in **My Files**, while bad files showed a clear error and did not add a new library entry in the checks shown. | **Pass.** Valid files appeared in My Files. Unsupported, empty, oversized and unreadable files showed clear errors without adding a new record in the checks shown. | [Unreadable PDF](evidence/sec06-unreadable-pdf-rejected.png), [empty file](evidence/sec06-empty-file-rejected.png); other cases checked manually. |
| USE-01 | Watched the messages shown while a file uploaded and processed, then tried bad files to see whether Kagaz explained the problem. Also opened a Reviewer document page to see whether a slow load eventually gave a useful message. | **Partial.** File errors were clear. A document page remained on “Loading Document Record...” during one check. | Manual check. |
| USE-03 | Used the **Tab** key instead of the mouse to move through important links and buttons. Checked that each focused control was visible and could be identified before pressing it. | **Pass.** Tab moved through the important buttons with visible focus. | Manual check; no screenshot saved. |
| AUD-01 | Opened the approved Gamma ltd invoice, selected **Audit Trail**, and read its history from upload through approval. Checked that each step had an actor and time, so the document's path could be followed later. | **Pass.** Eight entries covered upload, classification, extraction, submission, reviewer assignment, submission for approval, approval and policy validation. Actors and times were shown. | [Start of trail](evidence/aud01-audit-trail.png), [submission](evidence/aud01-submit-and-assignment.png), [approval](evidence/aud01-approval-and-validation.png), [approved document](evidence/aud01-approved-overview.png). |
| OBS-02 | Opened the Reviewer's queue and the completed Gamma ltd invoice. Checked that each page showed the document's current stage clearly, so a person could tell whether it still needed review or had been approved. | **Pass.** The Reviewer queue showed `SUBMITTED`; the completed invoice showed `APPROVED`. | Manual check; approved document screenshot above. |



## Follow-up

- **PERF-02:** Accept and acknowledge the upload before lengthy extraction work, then retest the 3-second target.
- **USE-01:** Check why the Reviewer document page stayed on “Loading Document Record...”.
- Run the open reliability and log checks only in a test environment with the required access.

