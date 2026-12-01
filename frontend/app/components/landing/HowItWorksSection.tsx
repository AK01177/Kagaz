"use client";

import React from "react";

const STAGES = [
  {
    num: "01",
    tag: "DOCUMENT INGESTION",
    title: "Files enter your organization enclave",
    description:
      "Submitters upload PDF, PNG, JPG, or JPEG files up to 10 MB via the Document Intake dropzone. Empty or unsupported files are rejected immediately before entering the repository.",
    meta: "Accepted: .pdf · .png · .jpg · .jpeg · Max 10 MB",
  },
  {
    num: "02",
    tag: "INTELLIGENT EXTRACTION",
    title: "Text and structured fields are extracted",
    description:
      "Kagaz extracts native digital text from PDFs and runs local RapidOCR on scanned images, turning raw document pages into structured key-value fields.",
    meta: "Native PDF parsing + local OCR",
  },
  {
    num: "03",
    tag: "DETERMINISTIC CLASSIFICATION",
    title: "Documents are categorized by genre",
    description:
      "Each file is classified into organizational genres—such as Financial, HR, Academic, or General/Confidential—with confidence scores and optional manual override.",
    meta: "Taxonomy classification + confidence scoring",
  },
  {
    num: "04",
    tag: "POLICY VALIDATION",
    title: "Rules are checked against active policies",
    description:
      "Documents are evaluated against policies uploaded by Organization Admins. Findings are grouped into Violations (FAIL), Uncertainty (NEEDS_REVIEW), and Cleared (PASS) with citations.",
    meta: "Cited policy validation findings",
  },
  {
    num: "05",
    tag: "HUMAN VERIFICATION",
    title: "Flagged records route to reviewers",
    description:
      "Items with low extraction confidence or policy variances appear in the Verification Desk, where reviewers inspect the original PDF or image side-by-side and correct values.",
    meta: "Side-by-side preview + field correction",
  },
  {
    num: "06",
    tag: "FINAL APPROVAL",
    title: "Approvers record auditable decisions",
    description:
      "Verified documents advance to the Approvals queue. Approvers issue Approve or Reject decisions—with mandatory audit reasons on rejection—logged to the Audit Trail.",
    meta: "Immutable audit trail",
  },
];

export function HowItWorksSection() {
  return (
    <section id="how-it-works" className="lp-section">
      <div className="lp-container">
        <div className="lp-section-head">
          <span className="lp-eyebrow-plain">HOW KAGAZ WORKS</span>
          <h2>Six connected stages from raw file to verified record.</h2>
          <p>
            Every document progresses through a transparent pipeline inside your organization workspace, with clear handoffs between automated processing and human oversight.
          </p>
        </div>

        <ol className="lp-timeline">
          {STAGES.map((stage) => (
            <li key={stage.num} className="lp-timeline-item">
              <div className="lp-timeline-marker" aria-hidden="true">
                <span>{stage.num}</span>
              </div>
              <div className="lp-timeline-body">
                <div className="lp-timeline-top">
                  <span className="lp-timeline-tag">{stage.tag}</span>
                  <code>{stage.meta}</code>
                </div>
                <h3>{stage.title}</h3>
                <p>{stage.description}</p>
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
