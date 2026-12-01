"use client";

import React from "react";
import Link from "next/link";
import { AppShell, Badge, Icon } from "../components/AppShell";
import { ProtectedRoute } from "../components/ProtectedRoute";
import { useAuth } from "../context/AuthContext";
import { ROLE_LABELS, homeForRole } from "../lib/roles";

function ProfileContent() {
  const { user, activeOrgId, memberships } = useAuth();
  const dashboardHref = homeForRole(user?.role);

  if (!user) return null;

  const activeOrgName =
    memberships.find((m) => m.organization_id === (activeOrgId || user.organization_id))?.organization_name ||
    activeOrgId ||
    user.organization_id;

  const initials = (user.name || user.email || "K")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() || "")
    .join("");

  const formattedCreatedAt = user.created_at
    ? new Date(user.created_at).toLocaleDateString(undefined, {
        year: "numeric",
        month: "long",
        day: "numeric",
      })
    : null;

  return (
    <AppShell>
      <header className="page-head">
        <div className="crumb">
          <Icon name="contact" size={14} /> Account <span>/</span> Profile
        </div>
        <div className="head-main">
          <div>
            <h1>User Profile</h1>
            <p className="subline">AUTHENTICATED ACCOUNT DETAILS · ORGANIZATION MEMBERSHIP</p>
          </div>
          <div style={{ display: "flex", gap: "10px", alignItems: "center", flexWrap: "wrap" }}>
            <Link href="/settings" className="btn secondary" style={{ textDecoration: "none" }}>
              ← Back to Settings
            </Link>
            <Link href={dashboardHref} className="btn primary" style={{ textDecoration: "none" }}>
              Main Dashboard
            </Link>
          </div>
        </div>
      </header>

      <div className="intake-body" style={{ maxWidth: "720px" }}>
        <div className="library-card" style={{ marginTop: 0, padding: "28px" }}>
          <div style={{ display: "flex", alignItems: "center", gap: "18px", flexWrap: "wrap", marginBottom: "24px" }}>
            {user.avatar_url ? (
              /* eslint-disable-next-line @next/next/no-img-element */
              <img
                src={user.avatar_url}
                alt={`${user.name} profile picture`}
                style={{
                  width: "64px",
                  height: "64px",
                  borderRadius: "50%",
                  objectFit: "cover",
                  border: "1px solid var(--line)",
                }}
              />
            ) : (
              <div
                aria-hidden="true"
                style={{
                  width: "64px",
                  height: "64px",
                  borderRadius: "50%",
                  background: "var(--brand-surface)",
                  color: "var(--brand)",
                  border: "1px solid var(--brand-border)",
                  display: "grid",
                  placeItems: "center",
                  fontWeight: 700,
                  fontSize: "20px",
                }}
              >
                {initials || "K"}
              </div>
            )}

            <div style={{ flex: 1, minWidth: "200px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
                <h2 style={{ margin: 0, font: "600 22px 'Newsreader', Georgia, serif", color: "var(--ink)" }}>
                  {user.name}
                </h2>
                <Badge tone="green">{ROLE_LABELS[user.role] || user.role}</Badge>
              </div>
              <p style={{ margin: "4px 0 0", fontSize: "13px", color: "var(--secondary)" }}>
                {user.email}
              </p>
            </div>
          </div>

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
              gap: "14px",
              padding: "18px",
              background: "var(--surface-secondary)",
              borderRadius: "10px",
              border: "1px solid var(--line)",
            }}
          >
            <div>
              <span style={{ display: "block", fontSize: "11px", color: "var(--muted)", marginBottom: "4px" }}>
                Full Name
              </span>
              <b style={{ fontSize: "13px", color: "var(--ink)" }}>{user.name}</b>
            </div>

            <div>
              <span style={{ display: "block", fontSize: "11px", color: "var(--muted)", marginBottom: "4px" }}>
                Email Address
              </span>
              <b style={{ fontSize: "13px", color: "var(--ink)" }}>{user.email}</b>
            </div>

            {user.username && (
              <div>
                <span style={{ display: "block", fontSize: "11px", color: "var(--muted)", marginBottom: "4px" }}>
                  Username
                </span>
                <b style={{ fontSize: "13px", color: "var(--ink)" }}>{user.username}</b>
              </div>
            )}

            {formattedCreatedAt && (
              <div>
                <span style={{ display: "block", fontSize: "11px", color: "var(--muted)", marginBottom: "4px" }}>
                  Account Created
                </span>
                <b style={{ fontSize: "13px", color: "var(--ink)" }}>{formattedCreatedAt}</b>
              </div>
            )}

            {activeOrgName && (
              <div>
                <span style={{ display: "block", fontSize: "11px", color: "var(--muted)", marginBottom: "4px" }}>
                  Active Organization
                </span>
                <b style={{ fontSize: "13px", color: "var(--ink)" }}>{activeOrgName}</b>
              </div>
            )}

            <div>
              <span style={{ display: "block", fontSize: "11px", color: "var(--muted)", marginBottom: "4px" }}>
                Verification Status
              </span>
              <b style={{ fontSize: "13px", color: user.is_verified ? "var(--success)" : "var(--secondary)" }}>
                {user.is_verified ? "Identity Verified" : "Pending Verification"}
              </b>
            </div>
          </div>
        </div>
      </div>
    </AppShell>
  );
}

export default function ProfilePage() {
  return (
    <ProtectedRoute>
      <ProfileContent />
    </ProtectedRoute>
  );
}
