"use client";

import React from "react";
import Link from "next/link";

const CAPABILITIES = [
  {
    title: "Document Intake",
    description:
      "Drag-and-drop PDFs or scanned images into an organization-isolated repository. Search and filter deposited records by filename, ID, or category.",
    previewTitle: "Intake Dropzone",
    previewItems: ["Formats: PDF, PNG, JPG, JPEG", "Ceiling: 10 MB per file", "Status: UPLOADED → CLASSIFIED"],
    href: "/help?article=document-intake",
    linkLabel: "Read Intake guide →",
  },
  {
    title: "Intelligent Extraction",
    description:
      "Extracts key-value fields tailored to the document type alongside confidence indicators and a Grounded Assistant that answers questions with citations.",
    previewTitle: "Extracted Schema",
    previewItems: ["Key-value field mapping", "Per-field confidence meters", "Grounded Q&A with citations"],
    href: "/help?article=document-extraction",
    linkLabel: "Explore Extraction →",
  },
  {
    title: "Document Classification",
    description:
      "Organizes incoming files into Financial, HR, Academic, or General/Confidential genres, with a slide-over drawer to override classifications when needed.",
    previewTitle: "Genre Taxonomy",
    previewItems: ["Financial · HR · Academic", "General / Confidential", "Manual classification override"],
    href: "/help?article=document-extraction",
    linkLabel: "Learn Classification →",
  },
  {
    title: "Verification Desk",
    description:
      "Reviewers inspect flagged or low-confidence records alongside an embedded PDF/image viewer, correct extracted values, add comments, or request changes.",
    previewTitle: "Reviewer Workbench",
    previewItems: ["Embedded source file viewer", "Inline field verification", "Request changes & comments"],
    href: "/help?article=opening-verification",
    linkLabel: "View Verification Desk →",
  },
  {
    title: "Policy Governance",
    description:
      "Organization Admins upload versioned compliance policies scoped to specific document genres and run validation checks to surface violations early.",
    previewTitle: "Policy Findings",
    previewItems: ["FAIL · NEEDS_REVIEW · PASS", "Genre-scoped policy rules", "Cited policy excerpts"],
    href: "/help?article=policy-validation",
    linkLabel: "Read Policy guide →",
  },
  {
    title: "Approval Management",
    description:
      "Approvers review verified documents in a dedicated queue and record Approve or Reject decisions, with mandatory rationale on rejections.",
    previewTitle: "Decision Queue",
    previewItems: ["Approve / Reject actions", "Mandatory rejection reason", "Logged to Audit Trail"],
    href: "/help?article=approval-actions",
    linkLabel: "Read Approvals guide →",
  },
];

export function CapabilitiesSection() {
  return (
    <section id="capabilities" className="lp-section lp-section-alt">
      <div className="lp-container">
        <div className="lp-section-head">
          <span className="lp-eyebrow-plain">CORE CAPABILITIES</span>
          <h2>Built for teams that need structured records, not just file folders.</h2>
          <p>
            Each capability maps directly to a dedicated workspace view and role permission inside Kagaz.
          </p>
        </div>

        <div className="lp-cap-grid">
          {CAPABILITIES.map((cap) => (
            <div key={cap.title} className="lp-cap-card">
              <div className="lp-cap-text">
                <h3>{cap.title}</h3>
                <p>{cap.description}</p>
                <Link href={cap.href} className="lp-cap-link">
                  {cap.linkLabel}
                </Link>
              </div>
              <div className="lp-cap-preview" aria-hidden="true">
                <span>{cap.previewTitle}</span>
                <ul>
                  {cap.previewItems.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
