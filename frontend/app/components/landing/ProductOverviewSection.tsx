"use client";

import React from "react";

const OVERVIEW_ITEMS = [
  {
    title: "Document ingestion",
    description: "Deposit PDFs and scanned images (PNG, JPG, JPEG up to 10 MB) into an organization-scoped workspace.",
  },
  {
    title: "Text extraction",
    description: "Extract readable content from native digital PDFs as well as scanned imagery using local OCR.",
  },
  {
    title: "Document classification",
    description: "Categorize incoming files into business genres such as Financial, HR, Academic, or General/Confidential.",
  },
  {
    title: "Structured data extraction",
    description: "Convert unstructured document text into reviewable key-value fields with confidence indicators.",
  },
  {
    title: "Policy validation",
    description: "Evaluate documents against uploaded organization policies and surface cited Pass, Review, or Fail findings.",
  },
  {
    title: "Human verification",
    description: "Route low-confidence or flagged items to the Verification Desk so reviewers can inspect and correct fields.",
  },
  {
    title: "Approval workflows",
    description: "Move verified documents through a structured approval queue with mandatory reasons for rejections.",
  },
  {
    title: "Repository & audit history",
    description: "Search and filter deposited files while preserving a chronological audit trail of every workflow event.",
  },
];

export function ProductOverviewSection() {
  return (
    <section id="platform" className="lp-section lp-section-alt">
      <div className="lp-container">
        <div className="lp-section-head">
          <span className="lp-eyebrow-plain">PRODUCT OVERVIEW</span>
          <h2>More than document storage. An intelligent document lifecycle.</h2>
          <p>
            Kagaz connects every step between receiving a file and making an auditable decision—combining automated extraction and policy checks with human review where needed.
          </p>
        </div>

        <div className="lp-overview-grid">
          {OVERVIEW_ITEMS.map((item) => (
            <div key={item.title} className="lp-overview-item">
              <h3>{item.title}</h3>
              <p>{item.description}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
