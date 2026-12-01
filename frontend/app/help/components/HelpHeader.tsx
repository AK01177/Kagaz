"use client";

import React from "react";
import Link from "next/link";
import { HelpSearch } from "./HelpSearch";
import { useAuth } from "../../context/AuthContext";
import { homeForRole } from "../../lib/roles";

export function HelpHeader({
  categoryTitle,
  articleTitle,
  onSelectHome,
  onSelectArticle,
  onOpenMobileNav,
}: {
  categoryTitle?: string;
  articleTitle?: string;
  onSelectHome: () => void;
  onSelectArticle: (slug: string) => void;
  onOpenMobileNav: () => void;
}) {
  const { isAuthenticated, user } = useAuth();
  const homeHref = isAuthenticated ? homeForRole(user?.role) : "/";

  return (
    <header className="help-topbar">
      <div className="help-topbar-left">
        <button
          type="button"
          className="help-mobile-menu-btn"
          onClick={onOpenMobileNav}
          aria-label="Open documentation navigation"
        >
          ☰
        </button>

        <nav className="help-breadcrumbs" aria-label="Breadcrumb">
          <button type="button" onClick={onSelectHome} className="help-crumb-btn">
            Help Centre
          </button>
          {categoryTitle && (
            <>
              <span aria-hidden="true">/</span>
              <span className="help-crumb-cat">{categoryTitle}</span>
            </>
          )}
          {articleTitle && (
            <>
              <span aria-hidden="true">/</span>
              <span className="help-crumb-current">{articleTitle}</span>
            </>
          )}
        </nav>
      </div>

      <div className="help-topbar-right">
        <div className="help-topbar-search">
          <HelpSearch
            compact
            placeholder="Search docs..."
            onSelectArticle={onSelectArticle}
          />
        </div>
        {isAuthenticated && (
          <Link href="/settings" className="help-topbar-link">
            Settings
          </Link>
        )}
        <Link href={homeHref} className="help-topbar-cta">
          {isAuthenticated ? "Dashboard" : "Landing"}
        </Link>
      </div>
    </header>
  );
}
