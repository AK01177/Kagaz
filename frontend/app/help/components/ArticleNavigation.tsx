"use client";

import React from "react";
import { HELP_ARTICLES } from "../data/articles";

export function ArticleNavigation({
  currentSlug,
  onSelectArticle,
}: {
  currentSlug: string;
  onSelectArticle: (slug: string) => void;
}) {
  const idx = HELP_ARTICLES.findIndex((a) => a.slug === currentSlug);
  const prev = idx > 0 ? HELP_ARTICLES[idx - 1] : null;
  const next = idx >= 0 && idx < HELP_ARTICLES.length - 1 ? HELP_ARTICLES[idx + 1] : null;

  if (!prev && !next) return null;

  return (
    <nav className="help-prev-next" aria-label="Article pagination">
      <div>
        {prev && (
          <button
            type="button"
            onClick={() => onSelectArticle(prev.slug)}
            className="help-pager-btn prev"
          >
            <span>← Previous</span>
            <b>{prev.title}</b>
          </button>
        )}
      </div>
      <div>
        {next && (
          <button
            type="button"
            onClick={() => onSelectArticle(next.slug)}
            className="help-pager-btn next"
          >
            <span>Next →</span>
            <b>{next.title}</b>
          </button>
        )}
      </div>
    </nav>
  );
}
