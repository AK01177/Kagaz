export type HelpDiagramType =
  | "lifecycle"
  | "roles"
  | "inspector"
  | "confidence"
  | "auth-flow";

export interface HelpCallout {
  tone: "info" | "tip" | "warning";
  title: string;
  body: string;
}

export interface HelpSection {
  id: string;
  heading: string;
  paragraphs?: string[];
  steps?: string[];
  bullets?: { label: string; detail: string }[];
  callout?: HelpCallout;
  diagram?: HelpDiagramType;
}

export interface HelpArticle {
  slug: string;
  categoryId: string;
  title: string;
  description: string;
  readingTime: string;
  popular?: boolean;
  sections: HelpSection[];
  relatedSlugs: string[];
}

export interface HelpCategory {
  id: string;
  title: string;
  description: string;
  icon:
    | "book"
    | "grid"
    | "inbox"
    | "sliders"
    | "stamp"
    | "check"
    | "contact"
    | "shield"
    | "settings"
    | "alert"
    | "file";
}

export const HELP_CATEGORIES: HelpCategory[] = [
  {
    id: "introduction",
    title: "Introduction",
    description: "Core concepts, platform purpose, and how Kagaz structures document workflows.",
    icon: "book",
  },
  {
    id: "getting-started",
    title: "Getting Started",
    description: "Create an account, sign in, and choose your organization workspace.",
    icon: "contact",
  },
  {
    id: "workspace-overview",
    title: "Workspace Overview",
    description: "Understand dashboard metrics, workflow notifications, and navigation.",
    icon: "grid",
  },
  {
    id: "document-management",
    title: "Document Management",
    description: "Upload PDFs and images, filter the ledger, and track document statuses.",
    icon: "inbox",
  },
  {
    id: "document-intelligence",
    title: "Document Intelligence",
    description: "Text extraction, AI genre classification, fields, and confidence scores.",
    icon: "sliders",
  },
  {
    id: "verification-desk",
    title: "Verification Desk",
    description: "Review flagged extractions side-by-side and submit verified records.",
    icon: "stamp",
  },
  {
    id: "approvals",
    title: "Approvals",
    description: "Inspect verified documents and record auditable approval or rejection decisions.",
    icon: "check",
  },
  {
    id: "organization-management",
    title: "Organization Management",
    description: "Manage organization members, assign roles, and switch active workspaces.",
    icon: "contact",
  },
  {
    id: "policies",
    title: "Policies",
    description: "Upload compliance policies and run policy validation checks on documents.",
    icon: "shield",
  },
  {
    id: "account-settings",
    title: "Account & Settings",
    description: "View your profile details, open Help, and sign out safely.",
    icon: "settings",
  },
  {
    id: "troubleshooting",
    title: "Troubleshooting",
    description: "Resolve upload limits, processing errors, permissions, and sign-in issues.",
    icon: "alert",
  },
];

export const HELP_ARTICLES: HelpArticle[] = [
  // 1. Introduction
  {
    slug: "what-is-kagaz",
    categoryId: "introduction",
    title: "What is Kagaz?",
    description: "An overview of Kagaz as an archival document intelligence, classification, and verification platform.",
    readingTime: "3 min read",
    popular: true,
    relatedSlugs: ["document-lifecycle", "creating-an-account", "document-intake"],
    sections: [
      {
        id: "overview",
        heading: "Platform purpose",
        paragraphs: [
          "Kagaz turns unstructured business files—such as invoices, receipts, resumes, academic transcripts, and legal contracts—into structured, policy-checked records.",
          "Instead of manually reading every PDF or scan and re-typing values into spreadsheets, Kagaz automates text extraction, genre classification, field extraction, and policy validation while keeping humans in control of low-confidence or high-impact decisions.",
        ],
      },
      {
        id: "problems-solved",
        heading: "Problems Kagaz solves",
        bullets: [
          {
            label: "Manual data entry",
            detail: "Dual-engine text extraction and OCR automatically capture structured key-value fields from native PDFs and scanned images.",
          },
          {
            label: "Inconsistent routing",
            detail: "Deterministic genre classification categorizes documents and routes uncertain items directly to the Verification Desk.",
          },
          {
            label: "Policy blind spots",
            detail: "Uploaded organization policies are checked against document contents to surface PASS, NEEDS_REVIEW, and FAIL findings with citations.",
          },
          {
            label: "Auditability",
            detail: "Every upload, classification override, verification action, and approval decision is recorded in an immutable audit trail.",
          },
        ],
      },
      {
        id: "interface-overview",
        heading: "Interface overview",
        paragraphs: [
          "The Kagaz workspace is organized around a persistent left sidebar and a focused main canvas:",
        ],
        bullets: [
          {
            label: "Left sidebar",
            detail: "Provides the Kagaz home button, notification bell, organization switcher, role-specific navigation links, and your account/settings footer.",
          },
          {
            label: "Main workspace",
            detail: "Displays the active view—such as the Workspace Overview, My Files ledger, Document Inspector, Verification Desk, or Approvals queue.",
          },
        ],
      },
    ],
  },
  {
    slug: "document-lifecycle",
    categoryId: "introduction",
    title: "Understanding the document lifecycle",
    description: "How a document moves from initial upload through extraction, policy checks, verification, and final approval.",
    readingTime: "4 min read",
    popular: true,
    relatedSlugs: ["document-statuses", "document-extraction", "opening-verification"],
    sections: [
      {
        id: "lifecycle-diagram",
        heading: "End-to-end workflow",
        paragraphs: [
          "Every file deposited into Kagaz follows a structured pipeline inside your organization's isolated workspace:",
        ],
        diagram: "lifecycle",
      },
      {
        id: "lifecycle-stages",
        heading: "Stage breakdown",
        steps: [
          "Intake & Upload: A Submitter deposits a PDF, PNG, JPG, or JPEG file (up to 10 MB) on the Documents page.",
          "Extraction & Classification: Kagaz extracts text (using native PDF parsing or RapidOCR for scans), classifies the document genre, and extracts structured fields with confidence scores.",
          "Policy Validation: The document is evaluated against active organization policies, producing cited PASS, NEEDS_REVIEW, or FAIL findings.",
          "Human Verification: If confidence is low or policy variances exist, Reviewers inspect the source document alongside extracted fields at the Verification Desk.",
          "Final Approval: Approvers review verified records and record an Approve or Reject decision with an audit reason.",
        ],
      },
    ],
  },

  // 2. Getting Started
  {
    slug: "creating-an-account",
    categoryId: "getting-started",
    title: "Creating an account and signing in",
    description: "How to register a new Kagaz account, meet password requirements, and sign in to your workspace.",
    readingTime: "3 min read",
    popular: true,
    relatedSlugs: ["selecting-organization", "dashboard-overview", "auth-problems"],
    sections: [
      {
        id: "registration",
        heading: "Creating a new account",
        paragraphs: [
          "Visit the Sign In page (/login) and select 'New to Kagaz? Create an account' to switch to registration mode.",
        ],
        steps: [
          "Enter your Full Name and Work Email Address.",
          "Create a password that satisfies all six real-time requirements shown below the password field.",
          "Click 'Create Account' to register. If email confirmation is enabled, confirm your email before signing in.",
        ],
      },
      {
        id: "password-rules",
        heading: "Password requirements",
        paragraphs: [
          "Kagaz enforces the following password rules dynamically as you type:",
        ],
        bullets: [
          { label: "Length", detail: "Between 8 and 16 characters inclusive." },
          { label: "Uppercase & lowercase", detail: "At least one uppercase letter (A–Z) and one lowercase letter (a–z)." },
          { label: "Number & special character", detail: "At least one digit (0–9) and at least one special character." },
        ],
      },
      {
        id: "signing-in",
        heading: "Signing in",
        paragraphs: [
          "On the Sign In form, enter your work email and password and click 'Sign In'. You can toggle password visibility with the Show/Hide button inside the password field.",
        ],
        diagram: "auth-flow",
      },
    ],
  },
  {
    slug: "selecting-organization",
    categoryId: "getting-started",
    title: "Selecting or joining an organization",
    description: "Choose an active organization workspace or create a new organization after signing in.",
    readingTime: "2 min read",
    relatedSlugs: ["creating-an-account", "organization-switching", "roles-permissions"],
    sections: [
      {
        id: "workspace-picker",
        heading: "Organization picker",
        paragraphs: [
          "All documents, policies, and audit trails in Kagaz are scoped to a specific organization enclave. Immediately after signing in, Kagaz routes you to the organization picker (/org-select).",
        ],
        steps: [
          "Review the list of organizations your account belongs to, along with your assigned role badge for each.",
          "Click an organization card to initialize that workspace enclave.",
          "Kagaz automatically lands you on the home page for your role in that organization.",
        ],
      },
      {
        id: "no-organization",
        heading: "If you belong to no organization yet",
        paragraphs: [
          "If your email is not yet a member of an organization, Kagaz displays an onboarding step where you can either join an existing organization as a Submitter or create a new organization and become its Organization Admin.",
        ],
      },
    ],
  },

  // 3. Workspace Overview
  {
    slug: "dashboard-overview",
    categoryId: "workspace-overview",
    title: "Dashboard, metrics & notifications",
    description: "Understand the Workspace Overview KPIs, alerts, notification center, and navigation.",
    readingTime: "3 min read",
    popular: true,
    relatedSlugs: ["document-intake", "what-is-kagaz", "navigation-basics"],
    sections: [
      {
        id: "metrics",
        heading: "Dashboard metrics",
        paragraphs: [
          "For Submitters, Reviewers, and Approvers, the Workspace Overview (/workspace/dashboard) summarizes real-time activity in your selected organization:",
        ],
        bullets: [
          { label: "Total Ingested", detail: "Total number of documents currently stored in your organization's repository." },
          { label: "Validated Rate", detail: "Percentage of documents that have reached VALIDATED or APPROVED status." },
          { label: "Awaiting Verification", detail: "Number of items currently queued in the Verification Desk." },
          { label: "Approvals Pending", detail: "Number of verified documents awaiting final sign-off." },
        ],
      },
      {
        id: "notifications",
        heading: "Workflow notifications",
        paragraphs: [
          "Click the alert icon next to the Kagaz logo in the sidebar (or in the top header on public pages) to open the Notification Center. Unread workflow events show a counter badge and link directly to the relevant document inspector.",
        ],
      },
      {
        id: "navigation-basics",
        heading: "Workspace navigation",
        paragraphs: [
          "Click the Kagaz logo at the top-left of the sidebar at any time to return to your role's main dashboard (or to the public landing page when browsing as a guest). Use the collapse button next to the logo to toggle between expanded and compact sidebar views.",
        ],
      },
    ],
  },

  // 4. Document Management
  {
    slug: "document-intake",
    categoryId: "document-management",
    title: "Uploading documents & intake",
    description: "Supported file formats, size ceilings, and how to deposit files into the Kagaz intake pipeline.",
    readingTime: "3 min read",
    popular: true,
    relatedSlugs: ["document-statuses", "document-extraction", "upload-failures"],
    sections: [
      {
        id: "supported-files",
        heading: "Supported formats and limits",
        bullets: [
          { label: "Accepted formats", detail: "PDF (.pdf), PNG (.png), JPG (.jpg), and JPEG (.jpeg)." },
          { label: "Maximum file size", detail: "10 MB per file. Empty (0 byte) files are rejected before upload." },
        ],
      },
      {
        id: "upload-steps",
        heading: "How to upload a document",
        steps: [
          "Open My Files (/workspace/documents) from the left sidebar or click 'Deposit File' from the Workspace Overview.",
          "Drag and drop a file onto the intake dropzone, or click the dropzone to select a file from your device.",
          "Confirm the selected file details and submit it to launch ingestion, text extraction, and genre classification.",
          "Once deposited, the new record appears in the repository table below; click any row to open the Document Inspector.",
        ],
      },
      {
        id: "filtering",
        heading: "Searching and filtering the ledger",
        paragraphs: [
          "Use the search bar and genre filter controls above the document table to locate files by filename, document ID, or assigned category.",
        ],
      },
    ],
  },
  {
    slug: "document-statuses",
    categoryId: "document-management",
    title: "Understanding document statuses",
    description: "What each workflow status badge means across intake, verification, and approval.",
    readingTime: "2 min read",
    relatedSlugs: ["document-lifecycle", "document-intake", "approval-actions"],
    sections: [
      {
        id: "status-list",
        heading: "Document status reference",
        bullets: [
          { label: "UPLOADED", detail: "File has been stored in the organization enclave and queued for processing." },
          { label: "EXTRACTED / CLASSIFIED", detail: "Text extraction and genre classification have completed." },
          { label: "VALIDATED", detail: "Policy validation has run against active organization policies." },
          { label: "NEEDS_REVIEW / REVIEW_REQUIRED", detail: "Low-confidence fields or policy variances require human review at the Verification Desk." },
          { label: "PENDING_APPROVAL", detail: "Verification is complete and the document is waiting for an Approver decision." },
          { label: "APPROVED", detail: "An Approver has signed off on the document." },
          { label: "REJECTED", detail: "An Approver rejected the document with a recorded audit reason." },
        ],
      },
    ],
  },

  // 5. Document Intelligence
  {
    slug: "document-extraction",
    categoryId: "document-intelligence",
    title: "Extraction, classification & confidence scores",
    description: "How Kagaz inspects documents, extracts structured fields, and routes low-confidence results.",
    readingTime: "4 min read",
    relatedSlugs: ["document-intake", "opening-verification", "policy-validation"],
    sections: [
      {
        id: "inspector-anatomy",
        heading: "Inside the Document Inspector",
        paragraphs: [
          "Opening a document (/workspace/documents/[id]) presents four focused tabs in the Document Inspector:",
        ],
        diagram: "inspector",
      },
      {
        id: "classification-and-fields",
        heading: "Classification and extracted fields",
        paragraphs: [
          "Kagaz classifies each document into genres such as Financial (invoices, receipts), HR (resumes, offer letters), Academic (transcripts), or General/Confidential (contracts, IDs), and extracts key-value fields tailored to that genre.",
          "If a document is misclassified, authorized users can click 'Correct Classification' in the document header to override the genre via the slide-over drawer.",
        ],
      },
      {
        id: "confidence-scores",
        heading: "Confidence scores & routing",
        paragraphs: [
          "Each classification and extracted field carries a confidence score. High-confidence records proceed smoothly, while uncertain extractions are flagged for human verification so inaccurate values never enter downstream records unreviewed.",
        ],
        diagram: "confidence",
      },
      {
        id: "grounded-assistant",
        heading: "Grounded Assistant tab",
        paragraphs: [
          "Inside the Document Inspector, the Grounded Assistant lets you ask natural-language questions about the active document. Responses include source citations pointing back to the extracted content.",
        ],
      },
    ],
  },

  // 6. Verification Desk
  {
    slug: "opening-verification",
    categoryId: "verification-desk",
    title: "Reviewing & verifying documents",
    description: "Use the Verification Desk to inspect source files alongside extracted fields and submit verified records.",
    readingTime: "3 min read",
    relatedSlugs: ["document-extraction", "approval-actions", "document-statuses"],
    sections: [
      {
        id: "review-queue",
        heading: "Opening the Verification Desk",
        paragraphs: [
          "Reviewers access pending items from the Verification Desk (/workspace/review) in the left sidebar. Selecting an item from the queue rail loads both the embedded source preview (PDF or image) and the extracted fields side-by-side.",
        ],
      },
      {
        id: "review-actions",
        heading: "Reviewing and submitting results",
        steps: [
          "Inspect the original PDF or image in the embedded viewer and compare it against the extracted fields.",
          "Correct any inaccurate field values or flag issues where clarification is needed.",
          "Add a review comment or request changes if the submitter must re-upload or clarify the file.",
          "When all fields are accurate, submit the verified document to advance it to the Approvals queue.",
        ],
      },
    ],
  },

  // 7. Approvals
  {
    slug: "approval-actions",
    categoryId: "approvals",
    title: "Approval queues & sign-off decisions",
    description: "How Approvers review verified documents and record Approve or Reject decisions.",
    readingTime: "3 min read",
    relatedSlugs: ["opening-verification", "document-statuses", "policy-validation"],
    sections: [
      {
        id: "approval-queue",
        heading: "Reviewing pending approvals",
        paragraphs: [
          "Approvers open Approvals (/workspace/approvals) from the sidebar to see all documents awaiting final sign-off.",
        ],
      },
      {
        id: "decisions",
        heading: "Approve and Reject actions",
        steps: [
          "Select a document in the approval queue to inspect its verified metadata and policy status.",
          "Click Approve or Reject to open the decision dialog.",
          "Provide an audit reason (mandatory for rejections) and optional comments.",
          "Confirm the decision. Every approval or rejection is logged permanently in the document's Audit Trail.",
        ],
        callout: {
          tone: "info",
          title: "Audit governance requirement",
          body: "Rejecting a document strictly requires a written reason so submitters and auditors have a clear record of why clearance was denied.",
        },
      },
    ],
  },

  // 8. Organization Management
  {
    slug: "roles-permissions",
    categoryId: "organization-management",
    title: "Members, roles & permissions",
    description: "Understand Kagaz workspace roles and how Organization Admins manage team access.",
    readingTime: "3 min read",
    relatedSlugs: ["organization-switching", "selecting-organization", "permission-issues"],
    sections: [
      {
        id: "role-matrix",
        heading: "Workspace roles",
        paragraphs: [
          "Access in Kagaz is enforced by role on both the frontend routes and backend APIs:",
        ],
        diagram: "roles",
      },
      {
        id: "managing-members",
        heading: "Managing organization members",
        paragraphs: [
          "Organization Admins open Members (/org/members) to view active members, invite new users by email with a designated role, or update existing member roles.",
        ],
      },
    ],
  },
  {
    slug: "organization-switching",
    categoryId: "organization-management",
    title: "Switching organizations",
    description: "Move between multiple organization workspaces using the sidebar switcher.",
    readingTime: "2 min read",
    relatedSlugs: ["selecting-organization", "roles-permissions"],
    sections: [
      {
        id: "switcher",
        heading: "Using the organization switcher",
        paragraphs: [
          "If your account belongs to more than one organization, a dropdown selector appears directly beneath your active organization name in the left sidebar.",
          "Selecting another organization updates your active context, refreshes your role permissions, and navigates to your home page in that organization.",
        ],
      },
    ],
  },

  // 9. Policies
  {
    slug: "policy-validation",
    categoryId: "policies",
    title: "Organizational policies & validation",
    description: "How policies are configured by Organization Admins and evaluated against uploaded documents.",
    readingTime: "3 min read",
    relatedSlugs: ["document-extraction", "approval-actions", "roles-permissions"],
    sections: [
      {
        id: "managing-policies",
        heading: "Uploading and managing policies",
        paragraphs: [
          "Organization Admins manage compliance rules under Policies (/org/policies). Policies can apply to all document types or target a specific genre (Financial, HR, Academic, or General/Confidential).",
        ],
        steps: [
          "Open Policies from the left sidebar.",
          "Upload a policy document with a name, version string, domain, and applicable document type.",
          "Track ingestion status and inspect policy versions directly from the policy list.",
        ],
      },
      {
        id: "running-validation",
        heading: "Running validation & reading results",
        paragraphs: [
          "Inside a document's Inspector, open the Policy Validation tab and click 'Run Policy Validation'. Findings are grouped into Violations (FAIL), Needs Review (NEEDS_REVIEW), and Cleared (PASS), each paired with source citations.",
        ],
      },
    ],
  },

  // 10. Account & Settings
  {
    slug: "account-and-settings",
    categoryId: "account-settings",
    title: "Profile, Settings & safe logout",
    description: "How to access Settings, view your Profile details, open Help, and sign out safely.",
    readingTime: "2 min read",
    relatedSlugs: ["creating-an-account", "dashboard-overview"],
    sections: [
      {
        id: "accessing-settings",
        heading: "Opening Settings",
        paragraphs: [
          "When signed in, a gear icon appears next to your name at the bottom of the left sidebar. Clicking this gear icon opens the Settings page (/settings)—it never logs you out automatically.",
        ],
      },
      {
        id: "profile-details",
        heading: "Viewing your Profile",
        paragraphs: [
          "Select Profile inside Settings (or visit /profile) to view your authenticated account details, including Full Name, Email Address, Active Organization, Role, Verification Status, and—when present on your account—Username, Profile Picture, and Account Creation Date.",
        ],
      },
      {
        id: "safe-logout",
        heading: "Logging out safely",
        paragraphs: [
          "To end your session, open Settings and click the Logout button. Kagaz clears your local authentication context, hides authenticated-only UI controls, and redirects you to the Sign In page.",
        ],
      },
    ],
  },

  // 11. Troubleshooting
  {
    slug: "upload-failures",
    categoryId: "troubleshooting",
    title: "Upload failures & processing errors",
    description: "Fix rejected uploads, file size limit errors, and stalled document processing.",
    readingTime: "3 min read",
    relatedSlugs: ["document-intake", "missing-documents"],
    sections: [
      {
        id: "common-upload-issues",
        heading: "Common upload errors",
        bullets: [
          { label: "Unsupported file type", detail: "Only PDF, PNG, JPG, and JPEG files are accepted. Convert DOCX or TIFF files to PDF before uploading." },
          { label: "File exceeds 10 MB", detail: "Compress large scanned PDFs or split multi-document packets so each upload stays under 10 MB." },
          { label: "Empty file (0 bytes)", detail: "Verify the file is readable locally and not an incomplete download." },
        ],
      },
      {
        id: "processing-errors",
        heading: "Processing or extraction issues",
        paragraphs: [
          "If a document shows unexpected text or fields, open the Document Inspector to check the Audit Trail tab and confidence meters. Low-resolution scans can be re-uploaded at higher clarity or corrected manually during Verification.",
        ],
      },
    ],
  },
  {
    slug: "missing-documents",
    categoryId: "troubleshooting",
    title: "Missing documents, permissions & sign-in issues",
    description: "Resolve missing repository items, role restriction screens, and expired session notices.",
    readingTime: "3 min read",
    relatedSlugs: ["organization-switching", "roles-permissions", "creating-an-account"],
    sections: [
      {
        id: "missing-docs",
        heading: "Missing documents",
        paragraphs: [
          "Documents are strictly isolated per organization. If you do not see an expected file, check the active organization name in the sidebar and switch to the organization where the document was deposited. Also clear any active search or genre filters on My Files.",
        ],
      },
      {
        id: "permission-issues",
        heading: "Access Restricted & permission issues",
        paragraphs: [
          "If you see an Access Restricted screen, your current role in the active organization does not include that section (for example, Approvals requires the Approver role, and Members/Policies require Organization Admin). Contact your Organization Admin to update your membership role.",
        ],
      },
      {
        id: "auth-problems",
        heading: "Authentication & session expiration",
        paragraphs: [
          "If your session expires, Kagaz redirects you to /login with a session notice. Sign in again with your work email and password, then re-select your organization to resume work.",
        ],
      },
    ],
  },
];

export const POPULAR_ARTICLE_SLUGS = [
  "what-is-kagaz",
  "document-lifecycle",
  "creating-an-account",
  "document-intake",
  "dashboard-overview",
];
