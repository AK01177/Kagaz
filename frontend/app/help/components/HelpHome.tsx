"use client";

import React from "react";
import { HELP_ARTICLES, HELP_CATEGORIES, POPULAR_ARTICLE_SLUGS } from "../data/articles";
import { HelpSearch } from "./HelpSearch";
import { Icon } from "../../components/AppShell";

export function HelpHome({
  onSelectArticle,
}: {
  onSelectArticle: (slug: string) => void;
}) {
  const popularArticles = POPULAR_ARTICLE_SLUGS.map((slug) =>
    HELP_ARTICLES.find((a) => a.slug === slug)
  ).filter((a): a is NonNullable<typeof a> => Boolean(a));

  return (
    <>
      <section className="lp-hero pub-help-hero">
        <div className="lp-container">
          <div className="pub-help-hero-inner">
            <span className="lp-eyebrow">
              <Icon name="book" size={13} /> Kagaz Help Centre
            </span>
            <h1>Everything you need to know about Kagaz.</h1>
            <p>
              Explore the platform, understand document workflows, and learn how to get the most out of Kagaz.
            </p>
            <div className="pub-help-search-wrap">
              <HelpSearch onSelectArticle={onSelectArticle} />
            </div>
          </div>
        </div>
      </section>

      <section className="lp-section lp-section-alt">
        <div className="lp-container">
          <div className="lp-section-head">
            <span className="lp-eyebrow-plain">DOCUMENTATION CATEGORIES</span>
            <h2>Browse guides by topic.</h2>
            <p>
              Select any article below to read step-by-step documentation for each part of the Kagaz platform.
            </p>
          </div>

          <div className="pub-help-cat-grid">
            {HELP_CATEGORIES.map((cat) => {
              const articles = HELP_ARTICLES.filter((a) => a.categoryId === cat.id);
              return (
                <div key={cat.id} className="pub-help-cat-card">
                  <div className="pub-help-cat-head">
                    <span className="help-category-icon">
                      <Icon name={cat.icon} size={16} />
                    </span>
                    <div>
                      <h3>{cat.title}</h3>
                      <p>{cat.description}</p>
                    </div>
                  </div>
                  <ul className="pub-help-cat-links">
                    {articles.map((article) => (
                      <li key={article.slug}>
                        <button
                          type="button"
                          onClick={() => onSelectArticle(article.slug)}
                        >
                          <span>{article.title}</span>
                          <span aria-hidden="true">→</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      <section className="lp-section">
        <div className="lp-container">
          <div className="lp-section-head">
            <span className="lp-eyebrow-plain">POPULAR ARTICLES</span>
            <h2>Quick-start references</h2>
          </div>

          <div className="help-popular-list">
            {popularArticles.map((article) => {
              const cat = HELP_CATEGORIES.find((c) => c.id === article.categoryId);
              return (
                <button
                  key={article.slug}
                  type="button"
                  onClick={() => onSelectArticle(article.slug)}
                  className="help-popular-row"
                >
                  <div className="help-popular-left">
                    <span className="help-popular-cat">{cat?.title}</span>
                    <b>{article.title}</b>
                    <small>{article.description}</small>
                  </div>
                  <span className="help-popular-arrow" aria-hidden="true">→</span>
                </button>
              );
            })}
          </div>
        </div>
      </section>
    </>
  );
}
