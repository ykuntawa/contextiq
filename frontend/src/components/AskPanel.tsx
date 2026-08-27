"use client";

import { useState } from "react";
import { MessageCircleQuestion } from "lucide-react";
import { Card, SectionTitle, Button, Textarea } from "@/components/ui";
import { api, ApiError, type AskResponse } from "@/lib/api";
import { AskResultView } from "@/components/AskResultView";

export function AskPanel({ applicationInstanceId }: { applicationInstanceId: number }) {
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AskResponse | null>(null);

  async function handleAsk() {
    if (!question.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const response = await api.askQuestion(question, { applicationInstanceId });
      setResult(response);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong.");
      setResult(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <div className="flex items-center gap-1.5 mb-3">
        <MessageCircleQuestion size={15} className="text-slate-400" />
        <SectionTitle>Ask about this document</SectionTitle>
      </div>
      <div className="flex flex-col gap-2">
        <Textarea
          placeholder="e.g. What are the SLA response hours for a P1 incident?"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          rows={2}
          className="w-full"
        />
        <div>
          <Button onClick={handleAsk} disabled={busy || !question.trim()}>
            {busy ? "Asking…" : "Ask"}
          </Button>
        </div>
      </div>

      {error && <p className="text-sm text-red-600 mt-3">{error}</p>}

      {result && (
        <div className="mt-4">
          <AskResultView result={result} />
        </div>
      )}
    </Card>
  );
}
