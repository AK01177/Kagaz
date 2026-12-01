"use client";

import React, { useRef, useEffect } from "react";
import { Button, Icon } from "../../../../components/AppShell";
import { AssistantMessage, DocumentInsights } from "../types";

interface AssistantTabProps {
  messages: AssistantMessage[];
  questionInput: string;
  queryingAssistant: boolean;
  insights: DocumentInsights | null;
  loadingInsights: boolean;
  onQuestionInputChange: (value: string) => void;
  onAskAssistant: (e?: React.FormEvent, customQuery?: string) => void;
}

export function AssistantTab({
  messages,
  questionInput,
  queryingAssistant,
  insights,
  loadingInsights,
  onQuestionInputChange,
  onAskAssistant,
}: AssistantTabProps) {
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, queryingAssistant]);

  const suggestedQuestions =
    insights?.suggested_questions && insights.suggested_questions.length > 0
      ? insights.suggested_questions
      : [
          "What is this document about based on its extracted fields?",
          "Which active organization policies apply to this document?",
          "Are there any missing details or low-confidence fields to review?",
        ];

  return (
    <div className="assistant-workspace">
      {/* Read-Only Notice & Document + Policy Summary */}
      <div className="assistant-banner">
        <Icon name="shield" size={18} />
        <div style={{ flex: 1 }}>
          <b>Grounded Document &amp; Policy Assistant</b>
          <p style={{ margin: "2px 0 0" }}>
            {loadingInsights && !insights
              ? "Analyzing document contents and checking applicable organization policies..."
              : insights?.overview ||
                "Answers are grounded strictly in this document's extractions and your organization's active policy documents."}
          </p>
          {insights && (
            <div style={{ marginTop: "8px", display: "flex", flexDirection: "column", gap: "6px" }}>
              <div style={{ fontSize: "11px", color: "var(--secondary)" }}>
                <b>Policy Check:</b> {insights.policy_status_note}
              </div>
              {insights.applicable_policies.length > 0 && (
                <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                  {insights.applicable_policies.map((p) => (
                    <span
                      key={p.id}
                      style={{
                        fontSize: "10px",
                        background: "#FFFFFF",
                        border: "1px solid var(--brand-border)",
                        color: "var(--brand)",
                        padding: "2px 8px",
                        borderRadius: "999px",
                        fontWeight: 600,
                      }}
                    >
                      {p.name}{p.version ? ` v${p.version}` : ""}
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Dynamic Document & Policy Suggested Queries */}
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center" }}>
        <span style={{ fontSize: "10px", fontWeight: 600, color: "var(--muted)", textTransform: "uppercase" }}>
          Suggested Questions:
        </span>
        {suggestedQuestions.map((question) => (
          <button
            key={question}
            type="button"
            disabled={queryingAssistant}
            onClick={() => onAskAssistant(undefined, question)}
            style={{
              background: "white",
              border: "1px solid var(--line)",
              borderRadius: "14px",
              padding: "5px 11px",
              fontSize: "11px",
              cursor: queryingAssistant ? "not-allowed" : "pointer",
              color: "var(--ink)",
            }}
          >
            {question}
          </button>
        ))}
      </div>

      {/* Messages Stream */}
      <div className="chat-messages-container">
        {messages.map((m) => (
          <div
            key={m.id}
            className={`chat-bubble ${m.sender === "user" ? "user" : "assistant"}`}
          >
            <div>{m.content}</div>

            {/* Grounding & Uncertainty Indicators */}
            {m.sender === "assistant" && m.id !== "welcome" && (
              <div>
                {m.is_grounded ? (
                  <span
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: "4px",
                      fontSize: "10px",
                      color: "var(--green)",
                      fontWeight: 600,
                      marginTop: "6px",
                    }}
                  >
                    ✓ Grounded in document &amp; policy evidence
                  </span>
                ) : (
                  <span
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: "4px",
                      fontSize: "10px",
                      color: "var(--amber)",
                      fontWeight: 600,
                      marginTop: "6px",
                    }}
                  >
                    ⚠ Partial or ungrounded evidence
                  </span>
                )}

                {m.limitation && (
                  <div
                    style={{
                      marginTop: "8px",
                      background: "var(--amber-bg)",
                      border: "1px solid rgba(158, 109, 36, 0.2)",
                      borderRadius: "4px",
                      padding: "6px 10px",
                      fontSize: "10px",
                      color: "var(--amber)",
                    }}
                  >
                    <b>Limitation Notice:</b> {m.limitation}
                  </div>
                )}

                {/* Citations Grid */}
                {m.sources && m.sources.length > 0 && (
                  <div className="assistant-citations-grid">
                    <b style={{ fontSize: "10px", color: "var(--muted)", textTransform: "uppercase" }}>
                      Supporting Grounded Sources ({m.sources.length})
                    </b>
                    {m.sources.map((src, sIdx) => {
                      const type = src.source_type || "DOCUMENT_FIELD";
                      const badgeClass =
                        type === "POLICY_CHUNK"
                          ? "policy"
                          : type === "VALIDATION_FINDING"
                          ? "finding"
                          : "doc";

                      return (
                        <div className="assistant-source-card" key={sIdx}>
                          <div style={{ display: "flex", alignItems: "center", gap: "6px", marginBottom: "4px" }}>
                            <span className={`source-type-badge ${badgeClass}`}>
                              {type.replace(/_/g, " ")}
                            </span>
                            <strong style={{ fontSize: "11px", color: "var(--ink)" }}>{src.title}</strong>
                            <span style={{ color: "var(--muted)", fontSize: "10px", marginLeft: "auto" }}>
                              {src.reference}
                            </span>
                          </div>
                          <blockquote
                            style={{
                              margin: 0,
                              paddingLeft: "8px",
                              borderLeft: "2px solid var(--violet)",
                              fontSize: "10px",
                              color: "var(--body)",
                              fontStyle: "italic",
                            }}
                          >
                            &ldquo;{src.excerpt}&rdquo;
                          </blockquote>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            <div
              style={{
                fontSize: "9px",
                color: m.sender === "user" ? "rgba(255,255,255,0.7)" : "var(--muted)",
                alignSelf: "flex-end",
                marginTop: "4px",
              }}
            >
              {m.timestamp}
            </div>
          </div>
        ))}

        {queryingAssistant && (
          <div className="chat-bubble assistant">
            <div style={{ display: "flex", alignItems: "center", gap: "8px", color: "var(--muted)", fontSize: "11px" }}>
              <span>Synthesizing grounded citations...</span>
            </div>
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* Query Input Box */}
      <form className="assistant-input-box" onSubmit={(e) => onAskAssistant(e)}>
        <input
          type="text"
          className="assistant-input-field"
          placeholder="Ask a question about document values or policy requirements..."
          aria-label="Ask assistant a question"
          value={questionInput}
          onChange={(e) => onQuestionInputChange(e.target.value)}
          disabled={queryingAssistant}
        />
        <Button
          type="submit"
          variant="primary"
          icon="search"
          disabled={!questionInput.trim() || queryingAssistant}
        >
          {queryingAssistant ? "Querying..." : "Ask Assistant"}
        </Button>
      </form>
    </div>
  );
}
