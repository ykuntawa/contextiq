"use client";

import { useRef, useState, type ChangeEvent } from "react";
import { Upload, FlaskConical, Sparkles, Zap } from "lucide-react";
import { api, ApiError, type TestExtractionResult } from "@/lib/api";
import { Card, SectionTitle, EmptyState, ConfidenceBar } from "@/components/ui";

export function TestExtractionPanel({ applicationId }: { applicationId: number }) {
  const [result, setResult] = useState<TestExtractionResult | null>(null);
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  async function handleTest(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setError(null);
    setTesting(true);
    try {
      const testResult = await api.testExtraction(applicationId, file);
      setResult(testResult);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Test extraction failed");
    } finally {
      setTesting(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  const usedRealLlm = result?.input_tokens !== null && result?.input_tokens !== undefined;
  const cacheHit = !!result?.cache_read_input_tokens && result.cache_read_input_tokens > 0;

  return (
    <Card>
      <div className="flex items-center justify-between mb-3">
        <SectionTitle>
          <span className="inline-flex items-center gap-1.5">
            <FlaskConical size={14} className="text-indigo-500" />
            Test extraction
          </span>
        </SectionTitle>
        <label className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium bg-indigo-600 text-white hover:bg-indigo-700 cursor-pointer transition-colors">
          <Upload size={14} strokeWidth={2.5} />
          {testing ? "Testing…" : "Upload sample document"}
          <input
            ref={fileInputRef}
            type="file"
            className="hidden"
            onChange={handleTest}
            disabled={testing}
          />
        </label>
      </div>
      <p className="text-xs text-slate-500 mb-3">
        Runs the current fields/prompts against a sample document (PDF, Word, Excel, or plain
        text) and shows what each field would extract — a preview only, nothing here is saved as
        extracted data. Text is extracted and optimized before sending to the LLM wherever
        possible, to keep token usage down.
      </p>

      {error && <p className="text-sm text-red-600 mb-3">{error}</p>}

      {result && (
        <>
          {usedRealLlm && (
            <div className="flex items-center gap-4 text-xs text-slate-500 border-t border-slate-100 pt-3 mb-3">
              <span className="inline-flex items-center gap-1">
                <Sparkles size={12} className="text-indigo-400" />
                {result.input_tokens!.toLocaleString()} in / {result.output_tokens!.toLocaleString()} out tokens
              </span>
              {cacheHit && (
                <span className="inline-flex items-center gap-1 text-emerald-600">
                  <Zap size={12} />
                  {result.cache_read_input_tokens!.toLocaleString()} cached (reused from a prior test)
                </span>
              )}
              {result.estimated_cost_usd !== null && (
                <span className="font-medium text-slate-700">
                  ${result.estimated_cost_usd!.toFixed(5)}
                </span>
              )}
            </div>
          )}
          <div className={`flex flex-col gap-1 ${!usedRealLlm ? "border-t border-slate-100 pt-3" : ""}`}>
            {result.fields.map((r) => (
              <div
                key={r.field_name}
                className="flex items-center justify-between px-3 py-2 rounded-lg hover:bg-slate-50"
              >
                <span className="font-mono text-xs text-slate-500 w-40 shrink-0">{r.field_name}</span>
                <span className="text-sm text-slate-900 flex-1">{r.value}</span>
                <ConfidenceBar value={r.confidence} />
              </div>
            ))}
            {result.fields.length === 0 && <EmptyState>No fields defined yet to test.</EmptyState>}
          </div>
        </>
      )}
    </Card>
  );
}
