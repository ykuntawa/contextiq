"use client";

import { useState } from "react";
import useSWR from "swr";
import { RequireAuth } from "@/components/RequireAuth";
import { PageHeader, Card, Button, Textarea, Select } from "@/components/ui";
import { AskResultView } from "@/components/AskResultView";
import {
  api,
  ApiError,
  type AskResponse,
  type ContextObjectRecord,
  type ApplicationDocumentWithChunkCount,
} from "@/lib/api";

type ScopeMode = "all" | "document_type" | "specific_document";

function AskWorkspace() {
  const [question, setQuestion] = useState("");
  const [scopeMode, setScopeMode] = useState<ScopeMode>("all");
  const [contextObjectId, setContextObjectId] = useState<number | undefined>(undefined);
  const [applicationInstanceId, setApplicationInstanceId] = useState<number | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AskResponse | null>(null);

  const { data: contextObjects } = useSWR<ContextObjectRecord[]>(
    "context-objects-for-ask",
    () => api.listContextObjects()
  );
  const { data: documents } = useSWR<ApplicationDocumentWithChunkCount[]>(
    "application-documents-for-ask",
    () => api.listApplicationDocuments()
  );

  const documentTypeOptions = (contextObjects ?? []).filter((c) => c.source_type === "application");

  async function handleAsk() {
    if (!question.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const response = await api.askQuestion(question, {
        contextObjectId: scopeMode === "document_type" ? contextObjectId : undefined,
        applicationInstanceId: scopeMode === "specific_document" ? applicationInstanceId : undefined,
      });
      setResult(response);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong.");
      setResult(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="max-w-3xl">
      <PageHeader
        title="Ask"
        description="Ask a free-form question grounded in your uploaded documents — defaults to searching everything, or narrow to one document type or a specific document below."
      />

      <Card>
        <div className="flex flex-col gap-3">
          <Textarea
            placeholder="e.g. What are the payment terms across our contracts and invoices?"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            rows={2}
            className="w-full"
          />

          <div className="flex items-center gap-2">
            <Select
              value={scopeMode}
              onChange={(e) => setScopeMode(e.target.value as ScopeMode)}
              className="w-48"
            >
              <option value="all">All documents</option>
              <option value="document_type">By document type</option>
              <option value="specific_document">By specific document</option>
            </Select>

            {scopeMode === "document_type" && (
              <Select
                value={contextObjectId ?? ""}
                onChange={(e) => setContextObjectId(e.target.value ? Number(e.target.value) : undefined)}
                className="flex-1"
              >
                <option value="">Select a document type…</option>
                {documentTypeOptions.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
            )}

            {scopeMode === "specific_document" && (
              <Select
                value={applicationInstanceId ?? ""}
                onChange={(e) =>
                  setApplicationInstanceId(e.target.value ? Number(e.target.value) : undefined)
                }
                className="flex-1"
              >
                <option value="">Select a document…</option>
                {(documents ?? []).map((d) => (
                  <option key={d.id} value={d.application_instance_id}>
                    {d.filename} ({d.application_name})
                    {d.chunk_count === 0 ? " — not yet embedded" : ""}
                  </option>
                ))}
              </Select>
            )}
          </div>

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
    </div>
  );
}

export default function AskPage() {
  return (
    <RequireAuth>
      <AskWorkspace />
    </RequireAuth>
  );
}
