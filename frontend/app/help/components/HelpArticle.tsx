"use client";

import React from "react";
import { HELP_CATEGORIES, HelpArticle as HelpArticleType } from "../data/articles";
import { HelpDiagram } from "./HelpDiagram";
import { RelatedArticles } from "./RelatedArticles";
import { ArticleNavigation } from "./ArticleNavigation";

export function HelpArticle({
  article,
  onSelectHome,
  onSelectArticle,
}: {
  article: HelpArticleType;
  onSelectHome: () => void;
  onSelectArticle: (slug: string) => void;
}) {
  const category = HELP_CATEGORIES.find((c) => c.id === article.categoryId);

  return (
    <article className="help-article">
      <header className="help-article-header">
        <div className="help-article-meta">
          <span className="help-article-cat">{category?.title || "Documentation"}</span>
          <span aria-hidden="true">·</span>
          <span className="help-article-time">{article.readingTime}</span>
        </div>
        <h1>{article.title}</h1>
        <p className="help-article-lead">{article.description}</p>
      </header>

      <div className="help-article-body">
        {article.sections.map((section) => (
          <section key={section.id} id={section.id} className="help-section">
            <h2>{section.heading}</h2>

            {section.paragraphs?.map((para, idx) => (
              <p key={idx}>{para}</p>
            ))}

            {section.steps && (
              <ol className="help-steps">
                {section.steps.map((step, idx) => (
                  <li key={idx}>
                    <span className="help-step-num" aria-hidden="true">
                      {idx + 1}
                    </span>
                    <span>{step}</span>
                  </li>
                ))}
              </ol>
            )}

            {section.bullets && (
              <ul className="help-bullets">
                {section.bullets.map((item) => (
                  <li key={item.label}>
                    <b>{item.label}:</b> <span>{item.detail}</span>
                  </li>
                ))}
              </ul>
            )}

            {section.diagram && <HelpDiagram type={section.diagram} />}

            {section.callout && (
              <div className={`help-callout ${section.callout.tone}`}>
                <b>{section.callout.title}</b>
                <p>{section.callout.body}</p>
              </div>
            )}
          </section>
        ))}
      </div>

      <RelatedArticles slugs={article.relatedSlugs} onSelectArticle={onSelectArticle} />

      <ArticleNavigation currentSlug={article.slug} onSelectArticle={onSelectArticle} />

      <div className="help-back-home-row">
        <button type="button" onClick={onSelectHome} className="help-back-home-btn">
          ← Back to Help Centre Home
        </button>
      </div>
    </article>
  );
}
