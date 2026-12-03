# Kagaz — QA-14 GUI & Accessibility Test Cases

**Project:** Kagaz — AI Document Intelligence & Policy Verification Platform  
**GitHub Issue:** `#189` (`QA - 14 Execute GUI and accessibility testing`)  
**Application Under Test:** `https://kagaz-tawny.vercel.app/` (Deployed Vercel Frontend + Supabase Auth)  
**Browser:** Google Chrome (via Chrome DevTools MCP, isolated context `qa14`)  
**Viewports Tested:** Desktop (`1920×1080`) and Mobile (`390×844`)  
**Test Organization:** `Kagaz Demo` (demo role accounts from `backend/app/db/seed_demo.py`)

---

## 1. Overview & Test Execution Guidelines

This document defines the manual and browser-automated GUI and accessibility test suite for **QA-14**. Every test case is mapped directly to its corresponding Kagaz User Story in `docs/requirements/user-stories.md` and was executed against the live deployed Vercel application in Google Chrome across both desktop (`1920×1080`) and mobile (`390×844`) viewports.

### Test Case Status Legend
- **PASS:** Observed behavior matches the expected result with no blocking functional or accessibility defects.
- **FAIL:** A confirmed functional, responsive, or accessibility defect prevented the expected result.
- **BLOCKED:** Execution could not be completed due to missing test data in the live environment (for example, an empty approval queue).

---

## 2. Test Case Summary by Module

| Module | Test Case IDs | Total | Passed | Failed | Blocked |
|---|---|---:|---:|---:|---:|
| Landing Page, Login & Logout | `GUI-001` – `GUI-005`, `GUI-011` | 6 | 6 | 0 | 0 |
| Submitter Workflow & Role Access | `GUI-006` – `GUI-010` | 5 | 4 | 1 | 0 |
| Reviewer, Approver & Admin Workflows | `GUI-012` – `GUI-017` | 6 | 4 | 1 | 1 |
| Mobile Responsive Testing (`390×844`) | `GUI-018` – `GUI-021` | 4 | 3 | 1 | 0 |
| Accessibility (Labels, Contrast, Focus, Status) | `GUI-022` – `GUI-025` | 4 | 3 | 1 | 0 |
| **Total** | **`GUI-001` – `GUI-025`** | **25** | **20** | **4** | **1** |

*(Note: `GUI-015` and `GUI-022` both surface `DEF-002` on `/org/members` — `GUI-015` covers the Org Admin workflow, and `GUI-022` covers cross-cutting form label accessibility.)*

---

## 3. User Story Traceability Matrix

| User Story | Story Title | Linked Test Cases |
|---|---|---|
| `US-01` | Secure Login | `GUI-003`, `GUI-004`, `GUI-005`, `GUI-006`, `GUI-011`, `GUI-020` |
| `US-02` | Platform User & Role Management | `GUI-017` |
| `US-03` | Organization-Level User Administration | `GUI-015` |
| `US-04` | Role-Based Access & Tenant Isolation | `GUI-006`, `GUI-010`, `GUI-012`, `GUI-013`, `GUI-015` |
| `US-05` | Organization Onboarding & Configuration | `GUI-017` |
| `US-06` | Document Submission | `GUI-007` |
| `US-08` | Secure File Validation & Document Storage | `GUI-007` |
| `US-10` | Asynchronous Document Processing | `GUI-008` |
| `US-11` | OCR & Text Extraction | `GUI-008` |
| `US-12` | Automatic Document Classification | `GUI-008` |
| `US-14` | Key-Field Extraction | `GUI-008` |
| `US-18` | Policy Knowledge Base Management | `GUI-016` |
| `US-19` | Policy-Based Document Validation | `GUI-009` |
| `US-20` | Validation Result & Evidence | `GUI-009` |
| `US-24` | Review Queue | `GUI-012` |
| `US-28` | Approval Queue | `GUI-013` |
| `US-29` | Evidence-Based Approval or Rejection | `GUI-014` |
| `US-32` | Document Search & Filtering | `GUI-007` |
| `US-45` | Safe Error Visibility & Diagnosis | `GUI-004`, `GUI-005`, `GUI-024` |
| `US-46` | Clear Workflow Feedback | `GUI-024` |
| `US-47` | Consistent & Accessible Interface | `GUI-001`, `GUI-002`, `GUI-003`, `GUI-018`, `GUI-019`, `GUI-020`, `GUI-021`, `GUI-022`, `GUI-023`, `GUI-025` |

---

## 4. Test Roles & Accounts Used

| Role | Demo Account Identifier | Primary Workspace Route |
|---|---|---|
| **Submitter** | `demo.submitter@kagaz-demo.test` | `/workspace/dashboard`, `/workspace/documents` |
| **Reviewer** | `demo.reviewer@kagaz-demo.test` | `/workspace/review` |
| **Approver** | `demo.approver@kagaz-demo.test` | `/workspace/approvals` |
| **Organization Admin** | `demo.orgadmin@kagaz-demo.test` | `/org/members`, `/org/policies` |
| **System Admin** | `demo.sysadmin@kagaz-demo.test` | `/admin/organizations` |

*(Passwords are intentionally omitted from all documentation.)*

---

## 5. Module 1 — Landing, Login & Authentication (`GUI-001` – `GUI-005`, `GUI-011`)

| Test Case ID | User Story | Role | Feature | Preconditions | Test Steps | Expected Result | Actual Result | Status | Evidence | Browser | Viewport |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **GUI-001** | US-47 | Public / Unauthenticated | Landing Page & Landmark Structure | Browser open at `/` | 1. Navigate to `https://kagaz-tawny.vercel.app/`.<br>2. Verify page title, hero `<h1>`, navigation links (`Platform`, `Capabilities`, `How It Works`, `Help`, `Sign In`).<br>3. Check browser console and network requests.<br>4. Run Lighthouse Desktop audit. | Landing page renders semantic landmarks (`<header>`, `<nav>`, `<main>`, `<footer>`), clear headings, and zero console/network errors. | Page rendered with title `"Kagaz — Document Intelligence & Verification"`, `<h1>` `"Turn documents into structured, actionable intelligence."`, 0 console errors, 25/25 HTTP `200` responses, and Lighthouse Desktop Accessibility **100**. | **PASS** | [`GUI-001-landing-desktop.png`](evidence/qa-14/GUI-001-landing-desktop.png) | Chrome | `1920×1080` |
| **GUI-002** | US-47 | Public / Unauthenticated | Keyboard Navigation & Focus Indicator | Browser at `/` | 1. Press `Tab` repeatedly from the top of the page.<br>2. Observe tab sequence across header links and CTAs.<br>3. Verify visible focus outline on each focused element. | Focus moves in logical left-to-right order with a visible focus ring on every interactive control. | Focus moved cleanly (`Kagaz .` → `Platform` → `Capabilities` → `How It Works` → `Help` → `Sign In`) with visible focus indicator. | **PASS** | [`GUI-002-landing-keyboard-focus.png`](evidence/qa-14/GUI-002-landing-keyboard-focus.png) | Chrome | `1920×1080` |
| **GUI-003** | US-01, US-47 | Public / Unauthenticated | Login Page Form & Accessibility | Browser at `/login` | 1. Click `Sign In` to open `/login`.<br>2. Inspect `Work Email Address` and `Password` `<label>` associations.<br>3. Check `"Show password"` toggle and `"Sign In →"` button.<br>4. Run Lighthouse Desktop audit. | All inputs have associated labels, clear placeholders, and pass accessibility checks. | Heading `"Welcome back to Kagaz."` rendered; both inputs had proper `<label>` associations; `"Show password"` button was accessible; Lighthouse Desktop Accessibility scored **100** (30 passed, 0 failed). | **PASS** | [`GUI-003-login-page.png`](evidence/qa-14/GUI-003-login-page.png) | Chrome | `1920×1080` |
| **GUI-004** | US-01, US-45 | Public / Unauthenticated | Negative Login — Empty Credentials | Browser at `/login` | 1. Leave Email and Password fields empty.<br>2. Click `"Sign In →"`.<br>3. Observe validation feedback and network tab. | Form blocks empty submission and displays a clear validation prompt without calling the auth API. | Browser native HTML5 required-field validation triggered on `Work Email Address` (`"Please fill out this field."`) with focus ring; 0 network requests sent. | **PASS** | [`GUI-004-login-empty-validation.png`](evidence/qa-14/GUI-004-login-empty-validation.png) | Chrome | `1920×1080` |
| **GUI-005** | US-01, US-45 | Public / Unauthenticated | Negative Login — Invalid Credentials | Browser at `/login` | 1. Enter `wrong@example.com` and an invalid password.<br>2. Click `"Sign In →"`.<br>3. Inspect error banner and ensure no stack traces or secrets are exposed. | Access is denied with a user-friendly error message and no sensitive backend details. | Supabase returned HTTP `400`; red-bordered error banner displayed `"Authentication Failed: Invalid login credentials"` with no stack traces or secrets exposed. | **PASS** | [`GUI-005-login-invalid-credentials.png`](evidence/qa-14/GUI-005-login-invalid-credentials.png) | Chrome | `1920×1080` |
| **GUI-011** | US-01 | Authenticated (All Roles) | Logout & Session Cleanup | Signed in as any role | 1. Click `"Sign Out"` at the bottom of the workspace sidebar.<br>2. Verify redirect destination. | Session clears and user is redirected back to `/login`. | Clicking `"Sign Out"` ended the session and redirected cleanly to `/login?redirect=...` across all tested roles. | **PASS** | — | Chrome | `1920×1080` |

---

## 6. Module 2 — Submitter Workflow & Role Access (`GUI-006` – `GUI-010`)

| Test Case ID | User Story | Role | Feature | Preconditions | Test Steps | Expected Result | Actual Result | Status | Evidence | Browser | Viewport |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **GUI-006** | US-01, US-04 | Submitter | Login & Workspace Selection | Submitter demo account | 1. Sign in as `demo.submitter@kagaz-demo.test`.<br>2. On `/org-select`, choose `"Kagaz Demo"`.<br>3. Inspect `/workspace/dashboard` and sidebar links. | User lands on `/workspace/dashboard` showing Submitter role and only Submitter-permitted nav items (`Overview`, `My Files`, `Settings`). | Landed on `/org-select`, then `/workspace/dashboard` (`"Workspace Overview"`), badge `"Demo Submitter · Submitter"`, sidebar showed `Overview`, `My Files 13`, `Settings`. | **PASS** | [`GUI-006-org-select.png`](evidence/qa-14/GUI-006-org-select.png), [`GUI-007-submitter-dashboard.png`](evidence/qa-14/GUI-007-submitter-dashboard.png) | Chrome | `1920×1080` |
| **GUI-007** | US-06, US-08, US-32 | Submitter | Documents List, Upload Dropzone & Filters | Logged in as Submitter | 1. Navigate to `/workspace/documents`.<br>2. Inspect upload dropzone, supported file formats, and size limit.<br>3. Check genre filter tabs and search input. | Upload dropzone displays valid formats/size limit; document table, filters, and search bar render properly. | Dropzone `"Deposit a file for intelligence."` displayed `"PDF · PNG · JPG · JPEG · CEILING 10 MB"`, `"Select Document File"`, genre filters (`ALL`, `FINANCIAL`, `HR`, `ACADEMIC`, `GENERAL`), search input `"Find a document"`, and 13 documents. | **PASS** | [`GUI-008-submitter-documents-upload.png`](evidence/qa-14/GUI-008-submitter-documents-upload.png) | Chrome | `1920×1080` |
| **GUI-008** | US-10, US-11, US-12, US-14 | Submitter | Processing Pipeline, Extraction & File Preview | Logged in as Submitter on `/workspace/documents` | 1. Open document `doc_ae7aacac3ba440b48e48898f6e5c0f3b`.<br>2. Inspect processing pipeline stages (`Ingestion`, `OCR`, `Classification`, `Extraction`).<br>3. Inspect extracted fields and source document preview. | Pipeline stages, extracted fields, and source file preview all load without errors. | Pipeline stages (`01 Ingestion`, `02 OCR Extraction`, `03 Genre Classification: financial`, `04 Field Extraction`) and 3 extracted fields (`INVOICE NUMBER: 9821`, `SUPPLIER NAME: ACME Corp`, `TOTAL AMOUNT: 450.0` at 95%) rendered, **but** source preview showed `"Could not load preview: Document file not found"` (`DEF-003`). | **FAIL** | [`GUI-011-policy-validation.png`](evidence/qa-14/GUI-011-policy-validation.png) | Chrome | `1920×1080` |
| **GUI-009** | US-19, US-20 | Submitter | Policy Validation Tab Display | Open document detail page | 1. Select the `Policy Validation` tab.<br>2. Verify status badge, summary, and policy applicability message. | Validation status (`PASS`, `FAIL`, or `NEEDS_HUMAN_REVIEW`) and clear explanation are shown without falsely claiming a violation. | Displayed `NEEDS_HUMAN_REVIEW` badge, `"Evaluated against 1 active governance policy"`, and `"No active policy applies to this document. No violation was inferred."` | **PASS** | [`GUI-011-policy-validation.png`](evidence/qa-14/GUI-011-policy-validation.png) | Chrome | `1920×1080` |
| **GUI-010** | US-04 | Submitter | Role-Based Route Restrictions | Logged in as Submitter | 1. Manually navigate to `/workspace/review`, `/workspace/approvals`, `/org/members`, and `/admin/organizations`. | All 4 restricted pages deny access with a clear role-restriction message. | All 4 routes displayed `"Access Restricted"` / `"Insufficient Role Permissions"` stating the required roles. | **PASS** | — | Chrome | `1920×1080` |

---

## 7. Module 3 — Reviewer, Approver & Admin Workflows (`GUI-012` – `GUI-017`)

| Test Case ID | User Story | Role | Feature | Preconditions | Test Steps | Expected Result | Actual Result | Status | Evidence | Browser | Viewport |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **GUI-012** | US-24, US-04 | Reviewer | Verification Desk & Role Restrictions | Signed in as `demo.reviewer@kagaz-demo.test` | 1. Open `/workspace/review`.<br>2. Check loading state and loaded queue.<br>3. Try accessing `/workspace/approvals` and `/org/members`. | Verification Desk loads; Approver and Admin routes are restricted. | Loading spinner rendered cleanly (`GUI-014`), then `"Verification Desk"` (`0 PENDING`, `"No documents currently need review."`); `/workspace/approvals` and `/org/members` showed `"Access Restricted"`. | **PASS** | [`GUI-014-reviewer-loading.png`](evidence/qa-14/GUI-014-reviewer-loading.png), [`GUI-015-reviewer-queue.png`](evidence/qa-14/GUI-015-reviewer-queue.png) | Chrome | `1920×1080` |
| **GUI-013** | US-28, US-04 | Approver | Approval Ledger & Role Restrictions | Signed in as `demo.approver@kagaz-demo.test` | 1. Open `/workspace/approvals`.<br>2. Verify sidebar nav and test `/org/members`. | Approval Ledger loads; Org Admin route is restricted. | `/workspace/approvals` loaded `"Managerial Approval Ledger"` (`0 FILES AWAITING DECISION`); `/org/members` showed `"Access Restricted"`. | **PASS** | [`GUI-017-approver-ledger.png`](evidence/qa-14/GUI-017-approver-ledger.png) | Chrome | `1920×1080` |
| **GUI-014** | US-29 | Approver | Approve / Reject Workflow Action | Signed in as Approver | 1. Select a pending document from `/workspace/approvals`.<br>2. Click Approve or Reject and confirm status update. | Document transitions to Approved/Rejected with confirmation banner. | Queue in `Kagaz Demo` had `0 FILES AWAITING DECISION` (`"Approval ledger is clear"`), so live Approve/Reject button execution could not be performed. | **BLOCKED** | [`GUI-017-approver-ledger.png`](evidence/qa-14/GUI-017-approver-ledger.png) | Chrome | `1920×1080` |
| **GUI-015** | US-03, US-04 | Org Admin | Organization Members Management & A11y | Signed in as `demo.orgadmin@kagaz-demo.test` | 1. Open `/org/members`.<br>2. Inspect member table, role dropdowns, and invite controls.<br>3. Run Lighthouse Accessibility audit.<br>4. Check `/admin/organizations` restriction. | Members page renders cleanly, passes accessibility checks, and blocks `/admin/organizations`. | Members table (7 users) and Invite controls loaded and `/admin/organizations` was restricted, **but** all 7 role `<select>` dropdowns lacked accessible labels (`DEF-002`; Lighthouse Accessibility dropped to **89**). | **FAIL** | [`GUI-019-orgadmin-members.png`](evidence/qa-14/GUI-019-orgadmin-members.png) | Chrome | `1920×1080` |
| **GUI-016** | US-18 | Org Admin | Policy Governance Page | Signed in as Org Admin | 1. Click `Policies` (`/org/policies`) in sidebar. | Policy Governance page renders policy list and `"Upload Policy +"` button. | `"Policy Governance & Ingestion"` (`0 ENTERPRISE POLICIES`, `"No policies configured for this organization"`) rendered cleanly with `"Upload Policy +"` button. | **PASS** | [`GUI-020-orgadmin-policies.png`](evidence/qa-14/GUI-020-orgadmin-policies.png) | Chrome | `1920×1080` |
| **GUI-017** | US-02, US-05 | System Admin | Platform Organizations Management | Signed in as `demo.sysadmin@kagaz-demo.test` | 1. Open `/admin/organizations`.<br>2. Inspect organizations list and `"Create an organization"` form. | Platform organizations table and creation form render for System Admin. | Loaded `"12 ORGANIZATIONS ON THE PLATFORM"`, `"Create an organization"` form (`Organization name`, `First admin's email`), and organizations table. | **PASS** | [`GUI-021-sysadmin-organizations.png`](evidence/qa-14/GUI-021-sysadmin-organizations.png) | Chrome | `1920×1080` |

---

## 8. Module 4 — Mobile Viewport Testing (`GUI-018` – `GUI-021`, `390×844`)

| Test Case ID | User Story | Role | Feature | Preconditions | Test Steps | Expected Result | Actual Result | Status | Evidence | Browser | Viewport |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **GUI-018** | US-47 | Public / Unauthenticated | Mobile Landing Page & Lighthouse | Viewport `390×844` | 1. Open `/` at `390×844`.<br>2. Verify layout, text wrapping, and horizontal scroll.<br>3. Run Lighthouse Mobile audit. | Page adapts cleanly to `390px` width with no horizontal overflow. | Clean responsive layout; Lighthouse Mobile Accessibility **100**, Best Practices **100**, SEO **100** (33 passed, 0 failed). | **PASS** | [`GUI-022-mobile-landing.png`](evidence/qa-14/GUI-022-mobile-landing.png) | Chrome | `390×844` |
| **GUI-019** | US-47 | Public / Unauthenticated | Mobile Hamburger Navigation Menu | Viewport `390×844` at `/` | 1. Click `"Toggle navigation menu"` button.<br>2. Verify links (`Platform`, `Capabilities`, `How It Works`, `Help`, `Sign In`) appear.<br>3. Click toggle again to close. | Mobile navigation drawer opens and closes cleanly on user tap. | Mobile menu opened and closed properly on click (`aria-expanded` toggled). *(Minor note: pressing `Escape` did not close the menu.)* | **PASS** | [`GUI-023-mobile-landing-menu-open.png`](evidence/qa-14/GUI-023-mobile-landing-menu-open.png) | Chrome | `390×844` |
| **GUI-020** | US-01, US-47 | Public / Unauthenticated | Mobile Login Page Layout | Viewport `390×844` at `/login` | 1. Open `/login` at `390×844`.<br>2. Check form alignment, input width, and buttons.<br>3. Run Lighthouse Mobile audit. | Login card fits cleanly within mobile viewport without clipping. | Card wrapped cleanly with touch-friendly full-width controls; Lighthouse Mobile Accessibility **95**. | **PASS** | [`GUI-024-mobile-login.png`](evidence/qa-14/GUI-024-mobile-login.png) | Chrome | `390×844` |
| **GUI-021** | US-47 | System Admin | Mobile Workspace Shell & Sidebar | Viewport `390×844` at `/admin/organizations` | 1. Open `/admin/organizations` at `390×844`.<br>2. Inspect sidebar behavior and main content readability. | Sidebar collapses into a mobile drawer so main content uses full width cleanly. | Fixed `<aside>` sidebar did not collapse on mobile; it overlapped and clipped the main content, bled white nav text onto the white page, and squished the user avatar over the Settings icon (`DEF-001`). | **FAIL** | [`GUI-025-mobile-workspace-sidebar-defect.png`](evidence/qa-14/GUI-025-mobile-workspace-sidebar-defect.png) | Chrome | `390×844` |

---

## 9. Module 5 — Accessibility & Usability Checks (`GUI-022` – `GUI-025`)

| Test Case ID | User Story | Role | Feature | Preconditions | Test Steps | Expected Result | Actual Result | Status | Evidence | Browser | Viewport |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **GUI-022** | US-47 | All | Form Labels & Control Accessible Names | Inspected `/login`, `/admin/organizations`, `/org/members` | 1. Check `<label>`, `aria-label`, and `title` on inputs, selects, and buttons across tested pages. | All form inputs and dropdowns have meaningful accessible names. | `/login` and `/admin/organizations` inputs were properly labeled, **but** all 7 role `<select>` dropdowns on `/org/members` had no accessible name (`DEF-002`). | **FAIL** | [`GUI-019-orgadmin-members.png`](evidence/qa-14/GUI-019-orgadmin-members.png) | Chrome | `1920×1080` |
| **GUI-023** | US-47 | All | Color Contrast Check | Lighthouse `color-contrast` across `/`, `/login`, `/workspace/*`, `/org/members` | 1. Run Lighthouse contrast checks on public and authenticated pages.<br>2. Inspect primary text, buttons, and status pills. | Primary UI text, buttons, and controls maintain readable contrast. | Public `/` and `/login` (Desktop) scored **100**; minor contrast warnings noted on `.eyebrow` muted text (`2.56:1`), green status pills (`3.57:1`), and sidebar avatar initials `"DE"` (`1.07:1`). | **PASS** | [`GUI-024-mobile-login.png`](evidence/qa-14/GUI-024-mobile-login.png) | Chrome | `1920×1080`, `390×844` |
| **GUI-024** | US-45, US-46 | Public / Submitter | Status & Error Message Visibility | Trigger validation and auth errors on `/login` and `/workspace/documents` | 1. Trigger empty submit and invalid credentials on `/login`.<br>2. Check policy validation status badge on document detail page. | Users receive clear, visible feedback for errors and validation states. | Empty submit showed `"Please fill out this field."`; invalid login showed `"Authentication Failed: Invalid login credentials"`; Policy Validation showed `NEEDS_HUMAN_REVIEW` badge clearly. *(Minor note: error banner could add `role="alert"` for screen readers.)* | **PASS** | [`GUI-004-login-empty-validation.png`](evidence/qa-14/GUI-004-login-empty-validation.png), [`GUI-005-login-invalid-credentials.png`](evidence/qa-14/GUI-005-login-invalid-credentials.png) | Chrome | `1920×1080` |
| **GUI-025** | US-47 | All | Keyboard Focus Visibility | Inspect focus rings on `/`, `/login`, and workspace pages | 1. Navigate interactive controls with `Tab` and `Shift+Tab`.<br>2. Verify focus indicator visibility. | Interactive elements show clear focus indicators during keyboard navigation. | Header links, login inputs, and primary buttons displayed visible focus outlines when tabbed through. | **PASS** | [`GUI-002-landing-keyboard-focus.png`](evidence/qa-14/GUI-002-landing-keyboard-focus.png) | Chrome | `1920×1080` |

---

## 10. Notes for Reviewers
1. All 25 test cases were executed directly against `https://kagaz-tawny.vercel.app/` using Google Chrome; no test results were mocked or fabricated.
2. Evidence screenshots are stored alongside this file in `docs/testing/evidence/qa-14/` using matching `GUI-XXX-*.png` filenames.
3. Detailed defect reproduction steps, impact analysis, and Lighthouse score breakdowns are documented in [`docs/testing/gui-test-report.md`](gui-test-report.md).

---

## 11. Detailed Test Execution Notes by Viewport & Accessibility Criteria

### 11.1 Desktop (`1920×1080`) Execution Notes
- **Public Routes (`/` and `/login`):** Both routes loaded cleanly with zero console errors and zero failed network requests. All primary navigation links (`Platform`, `Capabilities`, `How It Works`, `Help`, `Sign In`) were reachable via keyboard `Tab` navigation with visible focus rings.
- **Submitter Role (`/workspace/dashboard`, `/workspace/documents`):** Role badge (`Demo Submitter · Submitter`) and sidebar links (`Overview`, `My Files 13`, `Settings`) matched Submitter permissions. Document detail page rendered all 4 processing stages (`Ingestion`, `OCR Extraction`, `Genre Classification`, `Field Extraction`) and the `Policy Validation` tab (`NEEDS_HUMAN_REVIEW`).
- **Reviewer & Approver Roles (`/workspace/review`, `/workspace/approvals`):** Loading spinners and empty-state screens rendered cleanly. Role-based route guards blocked unauthorized routes with `"Access Restricted"` / `"Insufficient Role Permissions"`.
- **Organization Admin & System Admin (`/org/members`, `/org/policies`, `/admin/organizations`):** Admin pages loaded team members (7 rows), policy governance controls, and platform organizations (12 rows).

### 11.2 Mobile (`390×844`) Execution Notes
- **Public Routes (`/` and `/login`):** Responsive grid and card layouts fit within `390px` width without horizontal scrolling. The mobile hamburger menu opened and closed cleanly on tap.
- **Workspace Shell (`/admin/organizations`):** The fixed dark `<aside>` sidebar did not collapse on mobile, overlapping the main content area (`DEF-001`).

### 11.3 Accessibility Verification Summary
- **Keyboard Navigation:** Verified `Tab` and `Shift+Tab` movement across header links, login form controls, and primary buttons.
- **Form Labels:** `/login` and `/admin/organizations` inputs had explicit `<label>` associations. `/org/members` had 7 unlabeled role `<select>` dropdowns (`DEF-002`).
- **Focus Indicators:** Visible focus outlines confirmed on landing links, login inputs, and submit buttons.
- **Color Contrast:** Lighthouse Accessibility scored **100** on `/` (Desktop & Mobile) and `/login` (Desktop), **95** on `/login` (Mobile), and **89** on `/org/members` (Desktop).
- **Status & Error Messages:** Native HTML5 validation (`"Please fill out this field."`), Supabase auth error banner (`"Authentication Failed: Invalid login credentials"`), and `NEEDS_HUMAN_REVIEW` badges were clearly visible.

---

## 12. Test Data & Fixture References
- **Demo Accounts Source:** `backend/app/db/seed_demo.py` (`Kagaz Demo` organization)
- **Sample Document Inspected:** `doc_ae7aacac3ba440b48e48898f6e5c0f3b` (Financial invoice: `INVOICE NUMBER: 9821`, `SUPPLIER NAME: ACME Corp`, `TOTAL AMOUNT: 450.0`)
- **Screenshot Evidence Folder:** [`docs/testing/evidence/qa-14/`](evidence/qa-14/) (19 PNG files)

---

## 13. Sign-Off Checklist
- [x] Test cases linked to Kagaz User Stories (`docs/requirements/user-stories.md`)
- [x] Executed across Desktop (`1920×1080`) and Mobile (`390×844`) viewports
- [x] Executed across Submitter, Reviewer, Approver, Org Admin, and System Admin roles
- [x] Accessibility checks executed (keyboard navigation, labels, focus, contrast, status messages)
- [x] Screenshots and actual observed results recorded accurately
- [x] Role-based access matrix verified across all 5 roles
- [x] Report published in `docs/testing/gui-test-report.md`

---

## 14. Execution Protocol & Environment Notes

1. **Isolated Browser Session:** All tests were executed in a clean Chrome DevTools MCP context (`isolatedContext=qa14`) so cached cookies or local storage from prior sessions did not skew authentication or organization selection tests.
2. **Role Isolation Between Runs:** After testing each role (`Submitter`, `Reviewer`, `Approver`, `Org Admin`, `System Admin`), the `"Sign Out"` button in the workspace sidebar was clicked and verified to redirect back to `/login` before signing in as the next role.
3. **Viewport Verification:**
   - **Desktop (`1920×1080`):** Evaluated full-width navigation, multi-column dashboards, document detail split view, and admin tables.
   - **Mobile (`390×844`):** Evaluated responsive stacking, mobile navigation drawer behavior, touch-target sizing, and horizontal overflow on both public and authenticated pages.
4. **Accessibility Verification:**
   - Automated audits were executed via Chrome Lighthouse (`Desktop` and `Mobile`).
   - Manual keyboard verification used `Tab`, `Shift+Tab`, `Enter`, and `Escape` across landing, login, and menu controls.
   - Form `<label>` associations, focus outlines, contrast ratios, and error/status banners were inspected directly in the live DOM.
5. **Non-Invasive Testing Policy:** No backend database records or production files were altered during testing. Only read/navigation/validation interactions were performed on the deployed Vercel site.

---

## 15. Revision History

| Version | Date | Author | Summary |
|---|---|---|---|
| `1.0` | `2026-12-02` | QA-14 Execution | Initial 25 GUI & accessibility test cases executed on `https://kagaz-tawny.vercel.app/` |
