"use client";

import React, { useEffect, useState } from "react";
import { HelpSection } from "../data/articles";

export function TableOfContents({ sections }: { sections: HelpSection[] }) {
  const [activeId, setActiveId] = useState<string>(sections[0]?.id || "");

  useEffect(() => {
    if (sections.length === 0) return;

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            setActiveId(entry.target.id);
            break;
          }
        }
      },
      { rootMargin: "-90px 0px -65% 0px", threshold: 0.1 }
    );

    for (const sec of sections) {
      const el = document.getElementById(sec.id);
      if (el) observer.observe(el);
    }

    return () => observer.disconnect();
  }, [sections]);

  if (sections.length === 0) return null;

  return (
    <aside className="help-toc" aria-label="On this page">
      <div className="help-toc-inner">
        <span className="help-toc-title">ON THIS PAGE</span>
        <ul className="help-toc-list">
          {sections.map((sec) => (
            <li key={sec.id}>
              <a
                href={`#${sec.id}`}
                onClick={(e) => {
                  e.preventDefault();
                  const target = document.getElementById(sec.id);
                  if (target) {
                    target.scrollIntoView({ behavior: "smooth", block: "start" });
                    setActiveId(sec.id);
                  }
                }}
                className={activeId === sec.id ? "active" : ""}
              >
                {sec.heading}
              </a>
            </li>
          ))}
        </ul>
      </div>
    </aside>
  );
}
