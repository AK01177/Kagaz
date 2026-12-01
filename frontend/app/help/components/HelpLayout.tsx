"use client";

import React, { useCallback, useMemo } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { PublicLayout } from "../../components/PublicLayout";
import { HELP_ARTICLES, HELP_CATEGORIES } from "../data/articles";
import { HelpHome } from "./HelpHome";
import { HelpArticle } from "./HelpArticle";
import { HelpSearch } from "./HelpSearch";
import { TableOfContents } from "./TableOfContents";

export function HelpLayout() {
  const router = useRouter();
  const searchParams = useSearchParams();

  const articleParam = searchParams.get("article");
  const activeArticle = useMemo(
    () => (articleParam ? HELP_ARTICLES.find((a) => a.slug === articleParam) || null : null),
    [articleParam]
  );

  const activeCategory = useMemo(
    () => (activeArticle ? HELP_CATEGORIES.find((c) => c.id === activeArticle.categoryId) : undefined),
    [activeArticle]
  );

  const selectHome = useCallback(() => {
    router.push("/help", { scroll: true });
  }, [router]);

  const selectArticle = useCallback(
    (slug: string) => {
      router.push(`/help?article=${encodeURIComponent(slug)}`, { scroll: true });
    },
    [router]
  );

  return (
    <PublicLayout>
      {activeArticle ? (
        <div className="pub-help-article-wrap">
          <div className="lp-container">
            <div className="pub-help-subbar">
              <nav className="help-breadcrumbs" aria-label="Breadcrumb">
                <button type="button" onClick={selectHome} className="help-crumb-btn">
                  Help Centre
                </button>
                {activeCategory && (
                  <>
                    <span aria-hidden="true">/</span>
                    <span className="help-crumb-cat">{activeCategory.title}</span>
                  </>
                )}
                <span aria-hidden="true">/</span>
                <span className="help-crumb-current">{activeArticle.title}</span>
              </nav>

              <div className="pub-help-subbar-search">
                <HelpSearch compact placeholder="Search documentation..." onSelectArticle={selectArticle} />
              </div>
            </div>

            <div className="pub-help-article-grid">
              <div className="pub-help-article-main">
                <HelpArticle
                  article={activeArticle}
                  onSelectHome={selectHome}
                  onSelectArticle={selectArticle}
                />
              </div>

              <TableOfContents key={activeArticle.slug} sections={activeArticle.sections} />
            </div>
          </div>
        </div>
      ) : (
        <HelpHome onSelectArticle={selectArticle} />
      )}
    </PublicLayout>
  );
}
