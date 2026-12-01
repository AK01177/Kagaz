"use client";

import React from "react";
import Link from "next/link";
import { useAuth } from "../../context/AuthContext";
import { homeForRole } from "../../lib/roles";
import { Icon } from "../AppShell";

export function HeroSection() {
  const { isAuthenticated, user } = useAuth();

  const workflowStages = [
    { label: "Intake", status: "UPLOADED", detail: "PDF / Scan (≤10 MB)" },
    { label: "Extraction", status: "EXTRACTED", detail: "Text & structured fields" },
    { label: "Classification", status: "CLASSIFIED", detail: "Genre taxonomy" },
    { label: "Policy Check", status: "VALIDATED", detail: "PASS / REVIEW / FAIL" },
    { label: "Verification", status: "APPROVED", detail: "Human review & sign-off" },
  ];

  return (
    <section className="lp-hero">
      <div className="lp-container">
        <div className="lp-hero-grid">
          <div className="lp-hero-copy">
            <span className="lp-eyebrow">
              <Icon name="shield" size={13} /> From ingestion to verified decisions.
            </span>
            <h1>Turn documents into structured, actionable intelligence.</h1>
            <p>
              Kagaz transforms unstructured business documents into structured information through intelligent extraction, deterministic classification, policy validation and human verification.
            </p>
            <div className="lp-hero-actions">
              <a href="#platform" className="btn primary lp-btn-lg">
                Explore the Platform ↓
              </a>
              <Link
                href={isAuthenticated ? homeForRole(user?.role) : "/login"}
                className="btn secondary lp-btn-lg"
                style={{ textDecoration: "none" }}
              >
                {isAuthenticated ? "Open Workspace →" : "Sign In to Workspace →"}
              </Link>
            </div>
          </div>

          <div className="lp-hero-visual" aria-label="Kagaz document intelligence workflow">
            <div className="lp-hero-card">
              <div className="lp-hero-card-head">
                <span className="lp-hero-doc-title">
                  <Icon name="file" size={14} /> Commercial_Invoice_Record.pdf
                </span>
                <span className="lp-hero-spec">PDF · PNG · JPG · JPEG</span>
              </div>

              <div className="lp-hero-pipeline">
                {workflowStages.map((stage, i) => (
                  <div key={stage.label} className="lp-hero-stage">
                    <div className="lp-hero-stage-num">0{i + 1}</div>
                    <div className="lp-hero-stage-info">
                      <b>{stage.label}</b>
                      <small>{stage.detail}</small>
                    </div>
                    <code className="lp-hero-stage-status">{stage.status}</code>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
