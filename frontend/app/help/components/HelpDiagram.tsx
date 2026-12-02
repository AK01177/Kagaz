"use client";

import React from "react";
import { HelpDiagramType } from "../data/articles";
import { Icon } from "../../components/AppShell";

export function HelpDiagram({ type }: { type: HelpDiagramType }) {
  if (type === "lifecycle") {
    const stages = [
      { step: "01", title: "Intake", desc: "PDF / Image upload (≤10 MB)", status: "UPLOADED" },
      { step: "02", title: "Intelligence", desc: "OCR, genre & field extraction", status: "EXTRACTED" },
      { step: "03", title: "Policies", desc: "Check rules & citations", status: "VALIDATED" },
      { step: "04", title: "Verification", desc: "Human review if flagged", status: "NEEDS_REVIEW" },
      { step: "05", title: "Approval", desc: "Final sign-off & audit log", status: "APPROVED" },
    ];
    return (
      <figure className="help-diagram" aria-label="Kagaz document lifecycle diagram">
        <div className="help-diagram-grid">
          {stages.map((stage, idx) => (
            <div key={stage.step} className="help-diagram-node">
              <div className="help-diagram-step">{stage.step}</div>
              <div className="help-diagram-title">{stage.title}</div>
              <div className="help-diagram-desc">{stage.desc}</div>
              <code className="help-diagram-code">{stage.status}</code>
              {idx < stages.length - 1 && (
                <span className="help-diagram-arrow" aria-hidden="true">→</span>
              )}
            </div>
          ))}
        </div>
        <figcaption className="help-diagram-caption">
          Figure: End-to-end document progression inside an organization workspace.
        </figcaption>
      </figure>
    );
  }

  if (type === "inspector") {
    const tabs = [
      { name: "Overview", detail: "4-stage pipeline tracker, source preview, extracted key-value fields & confidence meters." },
      { name: "Policy Validation", detail: "Run validation and inspect Violations (FAIL), Uncertainty (NEEDS_REVIEW), and Cleared (PASS)." },
      { name: "Audit Trail", detail: "Chronological immutable record of uploads, overrides, reviews, and approvals." },
      { name: "Grounded Assistant", detail: "Ask questions about the document and inspect cited passages." },
    ];
    return (
      <figure className="help-diagram" aria-label="Document Inspector interface structure">
        <div className="help-mock-browser">
          <div className="help-mock-bar">
            <span className="help-mock-title">
              <Icon name="file" size={14} /> Document Inspector — <code>/workspace/documents/[id]</code>
            </span>
            <span className="help-mock-pill">Correct Classification</span>
          </div>
          <div className="help-mock-tabs">
            {tabs.map((t, i) => (
              <div key={t.name} className={`help-mock-tab ${i === 0 ? "active" : ""}`}>
                <b>{t.name}</b>
                <span>{t.detail}</span>
              </div>
            ))}
          </div>
        </div>
        <figcaption className="help-diagram-caption">
          Figure: Annotated view of the four tabs available inside the Document Inspector.
        </figcaption>
      </figure>
    );
  }

  if (type === "confidence") {
    return (
      <figure className="help-diagram" aria-label="Confidence routing logic">
        <div className="help-split-diagram">
          <div className="help-split-box success">
            <span className="help-split-tag">High confidence &amp; policies pass</span>
            <b>Automated clearance</b>
            <p>Fields are accepted and ready for downstream validation or approval.</p>
          </div>
          <div className="help-split-box warning">
            <span className="help-split-tag">Low confidence or policy variance</span>
            <b>Routed to Verification Desk</b>
            <p>Reviewers inspect the source PDF/image side-by-side before submission.</p>
          </div>
        </div>
        <figcaption className="help-diagram-caption">
          Figure: How extraction confidence and policy findings determine human review routing.
        </figcaption>
      </figure>
    );
  }

  if (type === "roles") {
    const roles = [
      { role: "Submitter", area: "/workspace/documents", access: "Upload files, view own documents, inspect results." },
      { role: "Reviewer", area: "/workspace/review", access: "Open Verification Desk, verify fields, request changes." },
      { role: "Approver", area: "/workspace/approvals", access: "Review verified items, record Approve or Reject decisions." },
      { role: "Organization Admin", area: "/org/members · /org/policies", access: "Manage org members, roles, and compliance policies." },
      { role: "System Admin", area: "/admin/organizations", access: "Manage platform-level organizations." },
    ];
    return (
      <figure className="help-diagram" aria-label="Kagaz role permissions overview">
        <div className="help-table-wrap">
          <table className="help-table">
            <thead>
              <tr>
                <th>Role</th>
                <th>Primary Area</th>
                <th>Capabilities</th>
              </tr>
            </thead>
            <tbody>
              {roles.map((r) => (
                <tr key={r.role}>
                  <td><b>{r.role}</b></td>
                  <td><code>{r.area}</code></td>
                  <td>{r.access}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </figure>
    );
  }

  // auth-flow
  const authSteps = [
    { label: "1. Sign In", detail: "Authenticate on /login with email & password" },
    { label: "2. Select Org", detail: "Pick an active workspace on /org-select" },
    { label: "3. Land in Role Home", detail: "Workspace Overview, Org Admin, or Platform Admin" },
  ];
  return (
    <figure className="help-diagram" aria-label="Authentication and workspace selection flow">
      <div className="help-flow-row">
        {authSteps.map((s, idx) => (
          <React.Fragment key={s.label}>
            <div className="help-flow-step">
              <b>{s.label}</b>
              <span>{s.detail}</span>
            </div>
            {idx < authSteps.length - 1 && <span className="help-flow-sep" aria-hidden="true">→</span>}
          </React.Fragment>
        ))}
      </div>
    </figure>
  );
}
