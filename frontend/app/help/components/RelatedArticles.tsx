"use client";

import React from "react";
import { HELP_ARTICLES, HELP_CATEGORIES } from "../data/articles";

export function RelatedArticles({
  slugs,
  onSelectArticle,
}: {
  slugs: string[];
  onSelectArticle: (slug: string) => void;
}) {
  const related = slugs
    .map((slug) => HELP_ARTICLES.find((a) => a.slug === slug))
    .filter((a): a is NonNullable<typeof a> => Boolean(a));

  if (related.length === 0) return null;

  return (
    <section className="help-related" aria-label="Related articles">
      <h3>Related articles</h3>
      <div className="help-related-grid">
        {related.map((article) => {
          const cat = HELP_CATEGORIES.find((c) => c.id === article.categoryId);
          return (
            <button
              key={article.slug}
              type="button"
              onClick={() => onSelectArticle(article.slug)}
              className="help-related-card"
            >
              <span className="help-related-cat">{cat?.title || "Guide"}</span>
              <b>{article.title}</b>
              <small>{article.description}</small>
            </button>
          );
        })}
      </div>
    </section>
  );
}
