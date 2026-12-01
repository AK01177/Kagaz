"use client";

import React from "react";
import Link from "next/link";
import { useAuth } from "../../context/AuthContext";
import { homeForRole } from "../../lib/roles";

export function FinalCtaSection() {
  const { isAuthenticated, user } = useAuth();

  return (
    <section className="lp-section">
      <div className="lp-container">
        <div className="lp-cta-box">
          <h2>Bring structure to your document workflows.</h2>
          <p>
            Explore a more organized approach to document intelligence, verification and governance.
          </p>
          <div className="lp-cta-actions">
            <Link
              href={isAuthenticated ? homeForRole(user?.role) : "/login"}
              className="btn primary lp-btn-lg"
              style={{ textDecoration: "none" }}
            >
              {isAuthenticated ? "Open Workspace →" : "Sign In to Kagaz →"}
            </Link>
            <a href="#platform" className="btn secondary lp-btn-lg" style={{ textDecoration: "none" }}>
              Return to Platform Overview
            </a>
          </div>
        </div>
      </div>
    </section>
  );
}
