"use client";

import React, { useState } from "react";

interface ShowcaseView {
  id: string;
  label: string;
  route: string;
  title: string;
  summary: string;
  panels: { heading: string; lines: string[] }[];
}

const SHOWCASE_VIEWS: ShowcaseView[] = [
  {
    id: "overview",
    label: "Workspace Overview",
    route: "/workspace/dashboard",
    title: "Workspace Overview",
    summary:
      "Role-tailored operational hub displaying live repository counts, validation rate, pending verification and approval queues, and recent files.",
    panels: [
      {
        heading: "Summary Indicators",
        lines: ["Total Ingested", "Validated Rate", "Awaiting Verification", "Approvals Pending"],
      },
      {
        heading: "Quick Actions",
        lines: ["Sync Workspace Data", "Deposit File into Intake", "Open Verification Desk"],
      },
    ],
  },
  {
    id: "repository",
    label: "Document Repository",
    route: "/workspace/documents",
    title: "My Files & Intake Dropzone",
    summary:
      "Upload PDF, PNG, JPG, and JPEG files (up to 10 MB), filter the organization repository by genre or search query, and open any record.",
    panels: [
      {
        heading: "Intake Dropzone",
        lines: ["Drag & drop or browse local files", "Client-side type & 10 MB validation", "Launches extraction & classification"],
      },
      {
        heading: "Repository Ledger",
        lines: ["Filename & Document ID", "Detected genre & confidence", "Workflow status badge"],
      },
    ],
  },
  {
    id: "inspector",
    label: "Document Inspector",
    route: "/workspace/documents/[id]",
    title: "Four-Tab Document Inspector",
    summary:
      "Deep inspection view for any document: source preview alongside extracted fields, policy validation findings, audit timeline, and grounded Q&A.",
    panels: [
      {
        heading: "Inspector Tabs",
        lines: ["Overview & Extractions", "Policy Validation (PASS / REVIEW / FAIL)", "Audit Trail & Grounded Assistant"],
      },
      {
        heading: "Controls",
        lines: ["4-stage pipeline progress bar", "Correct Classification drawer", "Submit for Verification / Approval"],
      },
    ],
  },
  {
    id: "verification",
    label: "Verification Desk",
    route: "/workspace/review",
    title: "Human Verification Desk",
    summary:
      "Split-screen workbench pairing the queue rail with an embedded PDF/image viewer and extracted fields so reviewers can verify or request changes.",
    panels: [
      {
        heading: "Embedded Source Viewer",
        lines: ["Inline PDF and image preview", "Zoom and page controls", "Compare source against extracted values"],
      },
      {
        heading: "Reviewer Actions",
        lines: ["Correct extracted fields", "Add review comments", "Request changes or submit for approval"],
      },
    ],
  },
  {
    id: "approvals",
    label: "Approval Management",
    route: "/workspace/approvals",
    title: "Governance Approvals Queue",
    summary:
      "Dedicated decision queue for Approvers to review verified documents and record Approve or Reject decisions with audit reasons.",
    panels: [
      {
        heading: "Approval Queue",
        lines: ["Verified records awaiting sign-off", "Document & policy clearance context", "Single-click decision modal"],
      },
      {
        heading: "Decision Protocol",
        lines: ["Approve with policy notes", "Reject with mandatory audit reason", "Permanent Audit Trail entry"],
      },
    ],
  },
  {
    id: "governance",
    label: "Org & Policy Management",
    route: "/org/members · /org/policies",
    title: "Organization & Policy Administration",
    summary:
      "Organization Admins invite team members, assign roles, and upload versioned compliance policies scoped to specific document genres.",
    panels: [
      {
        heading: "Members & Roles",
        lines: ["Submitter · Reviewer · Approver", "Organization Admin", "Invite by email & update roles"],
      },
      {
        heading: "Policy Library",
        lines: ["Upload versioned policy documents", "Scope by document genre", "Inspect version ingestion status"],
      },
    ],
  },
];

export function ProductShowcaseSection() {
  const [activeId, setActiveId] = useState(SHOWCASE_VIEWS[0].id);
  const current = SHOWCASE_VIEWS.find((v) => v.id === activeId) || SHOWCASE_VIEWS[0];

  return (
    <section id="showcase" className="lp-section">
      <div className="lp-container">
        <div className="lp-section-head">
          <span className="lp-eyebrow-plain">PRODUCT INTERFACE</span>
          <h2>Explore the Kagaz workspace before signing in.</h2>
          <p>
            Select a view below to see how Kagaz structures intake, inspection, human verification, approvals, and organization administration.
          </p>
        </div>

        <div className="lp-showcase-shell">
          <div className="lp-showcase-tabs" role="tablist" aria-label="Kagaz workspace views">
            {SHOWCASE_VIEWS.map((view) => (
              <button
                key={view.id}
                type="button"
                role="tab"
                aria-selected={view.id === activeId}
                onClick={() => setActiveId(view.id)}
                className={`lp-showcase-tab ${view.id === activeId ? "active" : ""}`}
              >
                {view.label}
              </button>
            ))}
          </div>

          <div className="lp-showcase-frame" role="tabpanel">
            <div className="lp-showcase-chrome">
              <div className="lp-showcase-sidebar" aria-hidden="true">
                <div className="lp-showcase-brand">Kagaz<span>.</span></div>
                <div className="lp-showcase-nav-items">
                  {SHOWCASE_VIEWS.map((v) => (
                    <div key={v.id} className={v.id === activeId ? "active" : ""}>
                      {v.label}
                    </div>
                  ))}
                </div>
              </div>

              <div className="lp-showcase-body">
                <div className="lp-showcase-head">
                  <div>
                    <code>{current.route}</code>
                    <h3>{current.title}</h3>
                  </div>
                </div>
                <p className="lp-showcase-summary">{current.summary}</p>

                <div className="lp-showcase-panels">
                  {current.panels.map((panel) => (
                    <div key={panel.heading} className="lp-showcase-panel">
                      <b>{panel.heading}</b>
                      <ul>
                        {panel.lines.map((line) => (
                          <li key={line}>{line}</li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
