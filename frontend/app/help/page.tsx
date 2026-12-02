import React, { Suspense } from "react";
import { HelpLayout } from "./components/HelpLayout";

export default function HelpPage() {
  return (
    <Suspense
      fallback={
        <div style={{ padding: "40px", fontSize: "13px", color: "var(--muted)" }}>
          Loading Kagaz Help Centre…
        </div>
      }
    >
      <HelpLayout />
    </Suspense>
  );
}
