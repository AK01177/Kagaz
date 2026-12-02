"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useAuth } from "./context/AuthContext";
import { homeForRole } from "./lib/roles";

export function Header() {
  const pathname = usePathname();
  const { user, isAuthenticated, activeOrgId } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);

  const isHelp = pathname.startsWith("/help");
  const isLogin = pathname.startsWith("/login");
  const displayName = user?.name || user?.email?.split("@")[0];
  const workspaceHref = isAuthenticated ? homeForRole(user?.role) : "/login";

  const navLinks = [
    { href: "/#platform", label: "Platform", active: false },
    { href: "/#capabilities", label: "Capabilities", active: false },
    { href: "/#how-it-works", label: "How It Works", active: false },
    { href: "/help", label: "Help", active: isHelp },
  ];

  return (
    <header className="pub-header">
      <div className="pub-header-inner">
        <Link className="wordmark" href="/">
          Kagaz<span>.</span>
        </Link>

        <nav className="pub-nav" aria-label="Primary navigation">
          {navLinks.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className={item.active ? "active" : ""}
              aria-current={item.active ? "page" : undefined}
            >
              {item.label}
            </Link>
          ))}
        </nav>

        <div className="pub-header-actions">
          {isAuthenticated ? (
            <Link
              href={workspaceHref}
              className="pub-signin-btn"
              title={`Active in ${activeOrgId || user?.organization_id}`}
            >
              <span className="pub-status-dot" aria-hidden="true" />
              {displayName ? `Workspace · ${displayName}` : "Open Workspace"}
            </Link>
          ) : (
            <Link
              href="/login"
              className={`pub-signin-btn ${isLogin ? "active" : ""}`}
            >
              Sign In
            </Link>
          )}

          <button
            type="button"
            className="pub-mobile-toggle"
            onClick={() => setMobileOpen((prev) => !prev)}
            aria-expanded={mobileOpen}
            aria-label="Toggle navigation menu"
          >
            {mobileOpen ? "✕" : "☰"}
          </button>
        </div>
      </div>

      {mobileOpen && (
        <div className="pub-mobile-menu">
          {navLinks.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className={item.active ? "active" : ""}
              onClick={() => setMobileOpen(false)}
            >
              {item.label}
            </Link>
          ))}
          <Link
            href={workspaceHref}
            className="pub-mobile-signin"
            onClick={() => setMobileOpen(false)}
          >
            {isAuthenticated ? "Open Workspace" : "Sign In"}
          </Link>
        </div>
      )}
    </header>
  );
}

export function Footer() {
  return (
    <footer className="pub-footer">
      <div className="pub-footer-inner">
        <div className="pub-footer-brand">
          <Link className="wordmark" href="/">
            Kagaz<span>.</span>
          </Link>
          <p>
            Archival document intelligence, deterministic classification, policy validation, and human verification for organizations.
          </p>
        </div>

        <div className="pub-footer-cols">
          <div className="pub-footer-col">
            <span>Platform</span>
            <Link href="/#platform">Overview</Link>
            <Link href="/#how-it-works">How It Works</Link>
            <Link href="/#capabilities">Capabilities</Link>
            <Link href="/#showcase">Interface Showcase</Link>
          </div>
          <div className="pub-footer-col">
            <span>Resources</span>
            <Link href="/#governance">Security &amp; Governance</Link>
            <Link href="/help">Help Centre</Link>
            <Link href="/login">Sign In</Link>
          </div>
        </div>
      </div>

      <div className="pub-footer-bottom">
        <span>© {new Date().getFullYear()} Kagaz. All rights reserved.</span>
        <span>Document Intelligence &amp; Governance Platform</span>
      </div>
    </footer>
  );
}
