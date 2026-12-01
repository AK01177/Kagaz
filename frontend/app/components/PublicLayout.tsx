"use client";

import React from "react";
import { Header, Footer } from "../Header";

export function PublicLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="lp-root" style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      <Header />
      <main style={{ flex: 1 }}>{children}</main>
      <Footer />
    </div>
  );
}
