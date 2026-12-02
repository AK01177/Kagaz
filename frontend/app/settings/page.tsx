"use client";

import React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AppShell, Button, Icon } from "../components/AppShell";
import { ProtectedRoute } from "../components/ProtectedRoute";
import { useAuth } from "../context/AuthContext";
import { homeForRole } from "../lib/roles";

function SettingsContent() {
  const router = useRouter();
  const { user, logout } = useAuth();
  const dashboardHref = homeForRole(user?.role);

  const handleLogout = () => {
    logout();
    router.replace("/login");
  };

  return (
    <AppShell>
      <header className="page-head">
        <div className="crumb">
          <Icon name="settings" size={14} /> Account <span>/</span> Settings
        </div>
        <div className="head-main">
          <div>
            <h1>Settings</h1>
            <p className="subline">ACCOUNT PREFERENCES · SUPPORT · SESSION MANAGEMENT</p>
          </div>
          <div style={{ display: "flex", gap: "10px", alignItems: "center" }}>
            <Link href={dashboardHref} className="btn secondary" style={{ textDecoration: "none" }}>
              ← Back to Dashboard
            </Link>
          </div>
        </div>
      </header>

      <div className="intake-body" style={{ maxWidth: "720px", display: "flex", flexDirection: "column", gap: "16px" }}>
        <div className="library-card" style={{ marginTop: 0, padding: "24px" }}>
          <span className="eyebrow">ACCOUNT &amp; SUPPORT</span>
          <h2 style={{ margin: "6px 0 18px", font: "600 20px 'Newsreader', Georgia, serif", color: "var(--ink)" }}>
            Workspace Settings
          </h2>

          <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
            <Link
              href="/profile"
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: "16px",
                padding: "16px 18px",
                border: "1px solid var(--line)",
                borderRadius: "10px",
                background: "#FFFFFF",
                textDecoration: "none",
                color: "inherit",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: "14px" }}>
                <span
                  style={{
                    width: "38px",
                    height: "38px",
                    borderRadius: "8px",
                    background: "var(--brand-surface)",
                    color: "var(--brand)",
                    display: "grid",
                    placeItems: "center",
                    flexShrink: 0,
                  }}
                >
                  <Icon name="contact" size={18} />
                </span>
                <div>
                  <b style={{ display: "block", fontSize: "14px", color: "var(--ink)" }}>Profile</b>
                  <small style={{ fontSize: "12px", color: "var(--secondary)" }}>
                    View your account details, email address, and organization role.
                  </small>
                </div>
              </div>
              <span style={{ fontSize: "13px", color: "var(--muted)", fontWeight: 600 }}>→</span>
            </Link>

            <Link
              href="/help"
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: "16px",
                padding: "16px 18px",
                border: "1px solid var(--line)",
                borderRadius: "10px",
                background: "#FFFFFF",
                textDecoration: "none",
                color: "inherit",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: "14px" }}>
                <span
                  style={{
                    width: "38px",
                    height: "38px",
                    borderRadius: "8px",
                    background: "var(--surface-secondary)",
                    color: "var(--ink)",
                    display: "grid",
                    placeItems: "center",
                    flexShrink: 0,
                  }}
                >
                  <Icon name="book" size={18} />
                </span>
                <div>
                  <b style={{ display: "block", fontSize: "14px", color: "var(--ink)" }}>Help</b>
                  <small style={{ fontSize: "12px", color: "var(--secondary)" }}>
                    Read the Kagaz usage guide, workflow documentation, and navigation tips.
                  </small>
                </div>
              </div>
              <span style={{ fontSize: "13px", color: "var(--muted)", fontWeight: 600 }}>→</span>
            </Link>
          </div>
        </div>

        <div className="library-card" style={{ marginTop: 0, padding: "24px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "16px" }}>
            <div>
              <span className="eyebrow">SESSION</span>
              <h3 style={{ margin: "4px 0 4px", fontSize: "15px", fontWeight: 600, color: "var(--ink)" }}>
                Sign Out of Kagaz
              </h3>
              <p style={{ margin: 0, fontSize: "12px", color: "var(--secondary)" }}>
                End your current authenticated session and clear local workspace context.
              </p>
            </div>
            <Button variant="secondary" onClick={handleLogout}>
              Logout
            </Button>
          </div>
        </div>
      </div>
    </AppShell>
  );
}

export default function SettingsPage() {
  return (
    <ProtectedRoute>
      <SettingsContent />
    </ProtectedRoute>
  );
}
