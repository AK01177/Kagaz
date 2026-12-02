"use client";

import { useState } from "react";
import { Button } from "../../../../components/AppShell";
import { apiError } from "../../../../lib/api";

// Document states a submitter can send for review for the first time.
const SUBMITTABLE = ["UPLOADED", "CLASSIFIED", "EXTRACTED", "VALIDATED", "REVIEW_REQUIRED"];

interface SubmitPanelProps {
  documentId: string;
  status: string;
  reviewerComment?: string | null;
  fetchWithAuth: (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;
  onSubmitted: (newStatus: string) => void;
}

export function SubmitPanel({ documentId, status, reviewerComment, fetchWithAuth, onSubmitted }: SubmitPanelProps) {
  const [note, setNote] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isResubmit = status === "CHANGES_REQUESTED";
  if (!isResubmit && !SUBMITTABLE.includes(status)) return null;

  async function send() {
    setSending(true);
    setError(null);
    try {
      const res = await fetchWithAuth(`/api/documents/${documentId}/${isResubmit ? "resubmit" : "submit"}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ auto_route: false, comment: note.trim() || undefined }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setError(apiError(data, `Could not submit the document (HTTP ${res.status}).`));
        return;
      }
      setNote("");
      onSubmitted(data.status);
    } catch {
      setError("Could not reach the server. Try again.");
    } finally {
      setSending(false);
    }
  }

  return (
    <section className="library-card" style={{ margin: "16px 24px 0", padding: "18px 20px" }}>
      <h2 style={{ margin: "0 0 6px", fontSize: "16px" }}>
        {isResubmit ? "Changes requested" : "Ready to submit"}
      </h2>
      <p style={{ margin: "0 0 12px", fontSize: "12px", color: "var(--secondary)" }}>
        {isResubmit
          ? reviewerComment || "The reviewer asked for changes. Add a note and resubmit this document."
          : status === "UPLOADED"
          ? "Automatic processing did not finish. You can still submit it, and the reviewer will classify it."
          : "Send this document to a reviewer."}
      </p>
      {isResubmit && (
        <textarea
          rows={2}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="Note for the reviewer (optional)"
          aria-label="Note for the reviewer"
          style={{ width: "100%", marginBottom: "12px", padding: "8px 10px", fontSize: "12px", border: "1px solid var(--line)", borderRadius: "6px" }}
        />
      )}
      <Button variant="primary" icon="check" onClick={send} disabled={sending}>
        {sending ? "Submitting..." : isResubmit ? "Resubmit for review" : "Submit for review"}
      </Button>
      {error && (
        <p role="alert" style={{ margin: "10px 0 0", fontSize: "12px", color: "var(--error)", fontWeight: 600 }}>
          {error}
        </p>
      )}
    </section>
  );
}
