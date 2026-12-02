"use client";

import React, { useState } from "react";
import { HELP_ARTICLES, HELP_CATEGORIES } from "../data/articles";

export function HelpSidebar({
  activeSlug,
  onSelectHome,
  onSelectArticle,
  mobileOpen,
  onCloseMobile,
}: {
  activeSlug: string | null;
  onSelectHome: () => void;
  onSelectArticle: (slug: string) => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}) {
  const [collapsedCategories, setCollapsedCategories] = useState<Record<string, boolean>>({});

  const toggleCategory = (categoryId: string) => {
    setCollapsedCategories((prev) => ({
      ...prev,
      [categoryId]: !prev[categoryId],
    }));
  };

  const sidebarContent = (
    <nav className="help-nav-inner" aria-label="Documentation navigation">
      <button
        type="button"
        onClick={() => {
          onSelectHome();
          onCloseMobile();
        }}
        className={`help-nav-home ${activeSlug === null ? "active" : ""}`}
      >
        Documentation Home
      </button>

      <div className="help-nav-groups">
        {HELP_CATEGORIES.map((cat) => {
          const articles = HELP_ARTICLES.filter((a) => a.categoryId === cat.id);
          const hasActive = articles.some((a) => a.slug === activeSlug);
          const isCollapsed = Boolean(collapsedCategories[cat.id]) && !hasActive;

          return (
            <div key={cat.id} className="help-nav-group">
              <button
                type="button"
                aria-expanded={!isCollapsed}
                onClick={() => toggleCategory(cat.id)}
                className="help-nav-cat-btn"
              >
                <span>{cat.title}</span>
                <span className="help-nav-chevron" aria-hidden="true">
                  {isCollapsed ? "+" : "−"}
                </span>
              </button>

              {!isCollapsed && (
                <ul className="help-nav-list">
                  {articles.map((article) => {
                    const isActive = activeSlug === article.slug;
                    return (
                      <li key={article.slug}>
                        <button
                          type="button"
                          onClick={() => {
                            onSelectArticle(article.slug);
                            onCloseMobile();
                          }}
                          className={`help-nav-link ${isActive ? "active" : ""}`}
                          aria-current={isActive ? "page" : undefined}
                        >
                          {article.title}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          );
        })}
      </div>
    </nav>
  );

  return (
    <>
      <aside className="help-sidebar-desktop">{sidebarContent}</aside>

      {mobileOpen && (
        <div className="help-drawer-backdrop" onClick={onCloseMobile}>
          <aside
            className="help-drawer"
            onClick={(e) => e.stopPropagation()}
            aria-label="Documentation menu"
          >
            <div className="help-drawer-head">
              <b>Documentation</b>
              <button type="button" onClick={onCloseMobile} aria-label="Close documentation menu">
                ✕
              </button>
            </div>
            {sidebarContent}
          </aside>
        </div>
      )}
    </>
  );
}
