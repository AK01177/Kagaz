"use client";

import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import { HELP_ARTICLES, HELP_CATEGORIES, HelpArticle } from "../data/articles";
import { Icon } from "../../components/AppShell";

interface SearchResult {
  article: HelpArticle;
  categoryTitle: string;
  matchSnippet: string;
}

export function HelpSearch({
  onSelectArticle,
  placeholder = "Search documentation (e.g. upload, verification, policies, logout)...",
  compact = false,
}: {
  onSelectArticle: (slug: string) => void;
  placeholder?: string;
  compact?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listboxId = useId();

  const categoryMap = useMemo(() => {
    const map: Record<string, string> = {};
    for (const c of HELP_CATEGORIES) map[c.id] = c.title;
    return map;
  }, []);

  const results: SearchResult[] = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return [];
    const matched: { score: number; item: SearchResult }[] = [];

    for (const article of HELP_ARTICLES) {
      const titleMatch = article.title.toLowerCase().includes(q);
      const descMatch = article.description.toLowerCase().includes(q);
      const catTitle = categoryMap[article.categoryId] || "";
      const catMatch = catTitle.toLowerCase().includes(q);

      let contentSnippet = "";
      let contentMatch = false;
      for (const sec of article.sections) {
        if (sec.heading.toLowerCase().includes(q)) {
          contentMatch = true;
          contentSnippet = sec.heading;
          break;
        }
        const textPool = [
          ...(sec.paragraphs || []),
          ...(sec.steps || []),
          ...(sec.bullets || []).map((b) => `${b.label}: ${b.detail}`),
          sec.callout ? `${sec.callout.title}: ${sec.callout.body}` : "",
        ];
        const hit = textPool.find((line) => line.toLowerCase().includes(q));
        if (hit) {
          contentMatch = true;
          contentSnippet = hit.length > 110 ? hit.slice(0, 110) + "…" : hit;
          break;
        }
      }

      if (titleMatch || descMatch || catMatch || contentMatch) {
        const score = (titleMatch ? 10 : 0) + (descMatch ? 5 : 0) + (catMatch ? 3 : 0) + (contentMatch ? 2 : 0);
        matched.push({
          score,
          item: {
            article,
            categoryTitle: catTitle,
            matchSnippet: contentSnippet || article.description,
          },
        });
      }
    }

    matched.sort((a, b) => b.score - a.score);
    return matched.slice(0, 8).map((m) => m.item);
  }, [query, categoryMap]);

  useEffect(() => {
    function handleOutside(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, []);

  useEffect(() => {
    function handleShortcut(e: KeyboardEvent) {
      if ((e.key === "/" || (e.key === "k" && (e.metaKey || e.ctrlKey))) && !compact) {
        const tag = (e.target as HTMLElement)?.tagName;
        if (tag === "INPUT" || tag === "TEXTAREA") return;
        e.preventDefault();
        inputRef.current?.focus();
      }
    }
    window.addEventListener("keydown", handleShortcut);
    return () => window.removeEventListener("keydown", handleShortcut);
  }, [compact]);

  const handleSelect = (slug: string) => {
    setOpen(false);
    setQuery("");
    onSelectArticle(slug);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (!open || results.length === 0) {
      if (e.key === "Escape") setOpen(false);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((prev) => (prev + 1) % results.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((prev) => (prev - 1 + results.length) % results.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      const target = results[activeIndex];
      if (target) handleSelect(target.article.slug);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  };

  return (
    <div ref={containerRef} className={`help-search ${compact ? "compact" : ""}`}>
      <div className="help-search-input-wrap">
        <span className="help-search-icon" aria-hidden="true">
          <Icon name="search" size={compact ? 14 : 16} />
        </span>
        <input
          ref={inputRef}
          type="search"
          role="combobox"
          aria-expanded={open && query.trim().length > 0}
          aria-controls={listboxId}
          aria-autocomplete="list"
          aria-label="Search Kagaz documentation"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setActiveIndex(0);
            setOpen(true);
          }}
          onFocus={() => {
            if (query.trim().length > 0) setOpen(true);
          }}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          className="help-search-input"
        />
        {!compact && !query && (
          <kbd className="help-search-kbd" aria-hidden="true">/</kbd>
        )}
      </div>

      {open && query.trim().length > 0 && (
        <div id={listboxId} className="help-search-results" role="listbox" aria-label="Documentation search results">
          {results.length === 0 ? (
            <div className="help-search-empty">
              <b>No matching articles found</b>
              <span>Try searching for &ldquo;upload&rdquo;, &ldquo;verification&rdquo;, &ldquo;policies&rdquo;, or &ldquo;logout&rdquo;.</span>
            </div>
          ) : (
            results.map((res, idx) => (
              <button
                key={res.article.slug}
                type="button"
                role="option"
                aria-selected={idx === activeIndex}
                className={`help-search-item ${idx === activeIndex ? "active" : ""}`}
                onMouseEnter={() => setActiveIndex(idx)}
                onClick={() => handleSelect(res.article.slug)}
              >
                <div className="help-search-item-top">
                  <b>{res.article.title}</b>
                  <span className="help-search-cat">{res.categoryTitle}</span>
                </div>
                <p>{res.matchSnippet}</p>
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}
