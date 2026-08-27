"use client";

import { use, useRef, useState, type ChangeEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import useSWR from "swr";
import { ChevronLeft, Upload, FileText, Sparkles } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import {
  api,
  fetcher,
  ApiError,
  type Application,
  type FieldDefinition,
  type TestExtractionResult,
} from "@/lib/api";
import { PageHeader, Card, Button, Input, ConfidenceBar } from "@/components/ui";

function FieldValueForm({
  fields,
  values,
  confidences,
  onChange,
}: {
  fields: FieldDefinition[];
  values: Record<string, string>;
  confidences?: Record<string, number>;
  onChange: (fieldName: string, value: string) => void;
}) {
  return (
    <div className="flex flex-col gap-3">
      {fields.map((f) => (
        <div key={f.id} className="flex items-center gap-3">
          <label className="w-40 shrink-0 text-xs font-mono text-slate-500">
            {f.field_name}
            {f.is_required && <span className="text-red-500 ml-0.5">*</span>}
          </label>
          <Input
            type={f.field_type === "number" ? "number" : f.field_type === "date" ? "date" : "text"}
            value={values[f.field_name] ?? ""}
            onChange={(e) => onChange(f.field_name, e.target.value)}
            className="flex-1"
            required={f.is_required}
          />
          {confidences && f.field_name in confidences && (
            <ConfidenceBar value={confidences[f.field_name]} />
          )}
        </div>
      ))}
      {fields.length === 0 && (
        <p className="text-sm text-slate-400">This Application has no fields defined yet.</p>
      )}
    </div>
  );
}

function CreateInstance({ applicationId }: { applicationId: number }) {
  const router = useRouter();
  const { data: applications } = useSWR<Application[]>("/applications", fetcher);
  const application = applications?.find((a) => a.id === applicationId);
  const { data: fields } = useSWR<FieldDefinition[]>(
    `/applications/${applicationId}/fields`,
    fetcher
  );

  const [mode, setMode] = useState<"upload" | "manual">("upload");
  const [file, setFile] = useState<File | null>(null);
  const [extracting, setExtracting] = useState(false);
  const [extractionResult, setExtractionResult] = useState<TestExtractionResult | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [inputEstimate, setInputEstimate] = useState<
    { kind: "text"; tokens: number } | { kind: "unknown"; sizeKb: number } | null
  >(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Rough mirror of app/llm/ollama.py's _build_field_instructions — close
  // enough for a chars/4 estimate, not meant to match byte-for-byte.
  function fieldInstructionsText(): string {
    const lines = ["Extract the following fields from the document below:"];
    for (const f of fields ?? []) {
      let line = `- ${f.field_name} (${f.field_type})`;
      if (f.is_required) line += " [required]";
      if (f.extraction_prompt) line += `: ${f.extraction_prompt}`;
      lines.push(line);
    }
    return lines.join("\n");
  }

  // Client-side, before the real call fires: text documents get a real
  // chars/4 estimate (same heuristic used everywhere else for input
  // tokens); anything else (PDF, image) has no cheap way to predict
  // tokens before a vision/document-aware provider actually processes
  // it, so this honestly shows file size instead of a fabricated number.
  async function estimateInput(selected: File) {
    const isText = selected.type === "text/plain" || selected.name.toLowerCase().endsWith(".txt");
    if (!isText) {
      setInputEstimate({ kind: "unknown", sizeKb: Math.round(selected.size / 1024) });
      return;
    }
    const text = await selected.text();
    const tokens = Math.ceil((text.length + fieldInstructionsText().length) / 4);
    setInputEstimate({ kind: "text", tokens });
  }

  const confidences = extractionResult
    ? Object.fromEntries(extractionResult.fields.map((f) => [f.field_name, f.confidence]))
    : undefined;

  function updateValue(fieldName: string, value: string) {
    setValues((v) => ({ ...v, [fieldName]: value }));
  }

  function switchMode(next: "upload" | "manual") {
    setMode(next);
    setError(null);
  }

  async function handleFileSelected(e: ChangeEvent<HTMLInputElement>) {
    const selected = e.target.files?.[0];
    if (!selected) return;
    setFile(selected);
    setExtractionResult(null);
    setError(null);
    setInputEstimate(null);
    // Fired before the real API call below, not awaited alongside it —
    // this is what makes it a *pre*-execution estimate rather than just
    // another way to show the same post-hoc numbers.
    void estimateInput(selected);
    setExtracting(true);
    try {
      const result = await api.testExtraction(applicationId, selected);
      setExtractionResult(result);
      const extracted: Record<string, string> = {};
      result.fields.forEach((f) => {
        extracted[f.field_name] = f.value;
      });
      setValues(extracted);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Extraction failed");
    } finally {
      setExtracting(false);
    }
  }

  async function handleCreate() {
    setError(null);
    setCreating(true);
    try {
      const instance = await api.createInstance(applicationId, false, values);
      if (mode === "upload" && file) {
        // Extraction already ran as a preview and was reviewed above —
        // attach the document for reference without re-triggering it,
        // which would silently overwrite the values just confirmed.
        await api.uploadDocument(applicationId, instance.id, file, true);
      }
      router.push(`/workspace/instances/${applicationId}/${instance.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create instance");
    } finally {
      setCreating(false);
    }
  }

  const canCreate = mode === "manual" || (mode === "upload" && extractionResult !== null);

  return (
    <div className="max-w-2xl">
      <Link
        href={`/admin/applications/${applicationId}`}
        className="inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-900 mb-3"
      >
        <ChevronLeft size={14} strokeWidth={2.5} />
        {application?.name ?? "Application"}
      </Link>
      <PageHeader
        title={`Create instance — ${application?.name ?? ""}`}
        description="Upload a document and review what gets extracted, or enter field values directly."
      />

      <Card className="mb-6">
        <div className="flex gap-1 mb-4 border-b border-slate-100">
          <button
            onClick={() => switchMode("upload")}
            className={`px-3 py-2 text-sm font-medium border-b-2 -mb-px transition-colors ${
              mode === "upload"
                ? "border-indigo-600 text-indigo-700"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            Upload document
          </button>
          <button
            onClick={() => switchMode("manual")}
            className={`px-3 py-2 text-sm font-medium border-b-2 -mb-px transition-colors ${
              mode === "manual"
                ? "border-indigo-600 text-indigo-700"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            Enter manually
          </button>
        </div>

        {mode === "upload" && (
          <div className="flex flex-col gap-4">
            <label className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium bg-indigo-600 text-white hover:bg-indigo-700 cursor-pointer transition-colors self-start">
              <Upload size={14} strokeWidth={2.5} />
              {extracting ? "Extracting…" : file ? file.name : "Choose a file"}
              <input
                ref={fileInputRef}
                type="file"
                className="hidden"
                onChange={handleFileSelected}
                disabled={extracting}
              />
            </label>

            {!extractionResult && inputEstimate && (
              <p className="text-xs text-slate-400 -mt-2">
                {inputEstimate.kind === "text" ? (
                  <>
                    ~<span className="font-medium text-slate-600 tabular-nums">{inputEstimate.tokens.toLocaleString()}</span>{" "}
                    input tokens estimated
                  </>
                ) : (
                  <>
                    {inputEstimate.sizeKb.toLocaleString()} KB file — no reliable token estimate for non-text
                    documents before the provider processes them
                  </>
                )}
              </p>
            )}

            {extractionResult && (
              <>
                <div className="flex items-center gap-2 text-xs text-slate-500 border-t border-slate-100 pt-3">
                  <FileText size={13} className="text-slate-400" />
                  Review the extracted values below — edit anything that&apos;s wrong before creating.
                  {extractionResult.input_tokens !== null && (
                    <span className="inline-flex items-center gap-1 ml-auto text-slate-400">
                      <Sparkles size={12} />
                      {extractionResult.input_tokens.toLocaleString()} in /{" "}
                      {extractionResult.output_tokens?.toLocaleString()} out
                    </span>
                  )}
                </div>
                <FieldValueForm
                  fields={fields ?? []}
                  values={values}
                  confidences={confidences}
                  onChange={updateValue}
                />
              </>
            )}
          </div>
        )}

        {mode === "manual" && (
          <FieldValueForm fields={fields ?? []} values={values} onChange={updateValue} />
        )}

        {error && <p className="text-sm text-red-600 mt-4">{error}</p>}

        <Button onClick={handleCreate} disabled={creating || !canCreate} className="mt-5">
          {creating ? "Creating…" : "Create instance"}
        </Button>
      </Card>
    </div>
  );
}

export default function CreateInstancePage({
  params,
}: {
  params: Promise<{ applicationId: string }>;
}) {
  const { applicationId } = use(params);

  return (
    <RequireAuth>
      <CreateInstance applicationId={Number(applicationId)} />
    </RequireAuth>
  );
}
