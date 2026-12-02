"use client";

import React from "react";

const VALUE_POINTS = [
  "Turn unstructured PDFs and scanned images into structured, reviewable fields.",
  "Give reviewers side-by-side visibility into the original file and extracted values.",
  "Evaluate uploaded documents against your organization's own policy rules.",
  "Route uncertain or flagged items to human verification before final approval.",
  "Organize approval decisions with mandatory audit reasons for rejections.",
  "Maintain clear visibility into document status and history across your team.",
];

const GOVERNANCE_PILLARS = [
  {
    title: "Deterministic classification",
    detail: "Categorizes documents into defined genres with confidence indicators and manual override support.",
  },
  {
    title: "Policy validation",
    detail: "Checks documents against active organization policies and surfaces cited PASS, NEEDS_REVIEW, and FAIL findings.",
  },
  {
    title: "Human oversight & verification",
    detail: "Pairs automated extraction with human review at the Verification Desk whenever confidence or policy findings require attention.",
  },
  {
    title: "Approval controls & audit history",
    detail: "Separates reviewer verification from final approver sign-off and records workflow events in a chronological Audit Trail.",
  },
  {
    title: "Organizational roles & isolation",
    detail: "Scopes documents, policies, and queues to each organization enclave with Submitter, Reviewer, Approver, and Admin roles.",
  },
];

export function WhyKagazSection() {
  return (
    <section id="governance" className="lp-section lp-section-alt">
      <div className="lp-container">
        <div className="lp-two-col">
          <div>
            <span className="lp-eyebrow-plain">WHY KAGAZ</span>
            <h2 className="lp-col-heading">Structured workflows instead of manual document chasing.</h2>
            <p className="lp-col-lead">
              Kagaz is designed for organizations that want automated extraction and policy checks without losing human accountability.
            </p>
            <ul className="lp-check-list">
              {VALUE_POINTS.map((point) => (
                <li key={point}>
                  <span aria-hidden="true">✓</span>
                  <span>{point}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="lp-gov-panel">
            <span className="lp-eyebrow-plain">GOVERNANCE &amp; RELIABILITY</span>
            <h2 className="lp-col-heading">Automated processing paired with human review.</h2>
            <p className="lp-col-lead">
              Automated systems can surface structure quickly, while human reviewers and approvers remain responsible for verifying uncertain or policy-sensitive records.
            </p>
            <div className="lp-gov-list">
              {GOVERNANCE_PILLARS.map((item) => (
                <div key={item.title} className="lp-gov-item">
                  <b>{item.title}</b>
                  <p>{item.detail}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
