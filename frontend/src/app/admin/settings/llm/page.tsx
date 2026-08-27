"use client";

import { useState, type FormEvent } from "react";
import useSWR from "swr";
import { KeyRound, ShieldCheck, Server } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import { api, fetcher, ApiError, type LLMConfig } from "@/lib/api";
import { PageHeader, Card, SectionTitle, Badge, Button, Input, Select } from "@/components/ui";

const DEFAULT_MODEL_BY_PROVIDER: Record<string, string> = {
  anthropic: "claude-sonnet-5",
  openai: "gpt-4o",
  ollama: "qwen2.5vl:7b",
};

function LlmSettings() {
  const { data: config, error, isLoading, mutate } = useSWR<LLMConfig>(
    "/llm-config",
    fetcher,
    { shouldRetryOnError: false }
  );
  const notConfigured = error instanceof ApiError && error.status === 404;

  const [provider, setProvider] = useState("anthropic");
  const [model, setModel] = useState(DEFAULT_MODEL_BY_PROVIDER.anthropic);
  const [apiKey, setApiKey] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [maxOutputTokens, setMaxOutputTokens] = useState("");
  const [maxCitations, setMaxCitations] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);

  const needsApiKey = provider === "anthropic" || provider === "openai";
  const isOllama = provider === "ollama";
  const outputTokensDefault = isOllama ? 2000 : 1536;

  function handleProviderChange(newProvider: string) {
    setProvider(newProvider);
    setModel(DEFAULT_MODEL_BY_PROVIDER[newProvider] ?? "");
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    setSuccess(false);
    setSubmitting(true);
    try {
      await api.setLlmConfig({
        provider,
        model,
        api_key: needsApiKey ? apiKey : undefined,
        base_url: isOllama && baseUrl ? baseUrl : undefined,
        max_output_tokens: maxOutputTokens ? Number(maxOutputTokens) : null,
        max_citations: maxCitations ? Number(maxCitations) : null,
      });
      setApiKey("");
      setSuccess(true);
      mutate();
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "Failed to save LLM config");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="max-w-lg">
      <PageHeader
        title="LLM Settings"
        description="BYOK for hosted providers — your API key is encrypted at rest and never displayed again after saving. Ollama runs locally, free, no key needed."
      />

      <Card className="mb-6">
        <SectionTitle>Current config</SectionTitle>
        {isLoading && <p className="text-sm text-slate-400">Loading…</p>}
        {notConfigured && <p className="text-sm text-slate-400">No LLM config set yet.</p>}
        {error && !notConfigured && <p className="text-sm text-red-600">{error.message}</p>}
        {config && (
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg bg-indigo-50 flex items-center justify-center shrink-0">
              {config.provider === "ollama" ? (
                <Server size={16} className="text-indigo-600" />
              ) : (
                <ShieldCheck size={16} className="text-indigo-600" />
              )}
            </div>
            <div className="text-sm">
              <p className="font-medium text-slate-900">
                {config.provider} / {config.model}
              </p>
              <p className="text-xs text-slate-400 font-mono">
                {config.api_key_last_4
                  ? `key ending in ${config.api_key_last_4}`
                  : config.base_url
                    ? config.base_url
                    : "local — no key needed"}
              </p>
              <p className="text-xs text-slate-400 mt-1">
                Insight generation: up to{" "}
                <span className="font-medium text-slate-600">
                  {config.max_output_tokens ?? (config.provider === "ollama" ? 2000 : 1536)}
                </span>{" "}
                output tokens,{" "}
                <span className="font-medium text-slate-600">{config.max_citations ?? 6}</span> citations max
                {config.max_output_tokens == null && config.max_citations == null && " (provider defaults)"}
              </p>
            </div>
          </div>
        )}
      </Card>

      <Card>
        <SectionTitle>Set / replace config</SectionTitle>
        <form onSubmit={handleSubmit} className="flex flex-col gap-3.5">
          <label className="flex flex-col gap-1.5 text-sm text-slate-700">
            Provider
            <Select value={provider} onChange={(e) => handleProviderChange(e.target.value)}>
              <option value="anthropic">Anthropic</option>
              <option value="ollama">Ollama (local, free, no API key)</option>
              <option value="openai">OpenAI (not yet implemented)</option>
            </Select>
          </label>

          <label className="flex flex-col gap-1.5 text-sm text-slate-700">
            Model
            <Input
              value={model}
              onChange={(e) => setModel(e.target.value)}
              placeholder={DEFAULT_MODEL_BY_PROVIDER[provider] ?? ""}
              required
            />
          </label>

          {needsApiKey && (
            <label className="flex flex-col gap-1.5 text-sm text-slate-700">
              API key
              <div className="relative">
                <KeyRound size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
                <Input
                  type="password"
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                  placeholder="sk-ant-…"
                  className="font-mono pl-9"
                  required
                  autoComplete="off"
                />
              </div>
            </label>
          )}

          {isOllama && (
            <label className="flex flex-col gap-1.5 text-sm text-slate-700">
              Server address (optional)
              <Input
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                placeholder="http://localhost:11434 (default)"
              />
            </label>
          )}

          <div className="grid grid-cols-2 gap-3">
            <label className="flex flex-col gap-1.5 text-sm text-slate-700">
              Max output tokens (Insight generation)
              <Input
                type="number"
                min={200}
                max={8000}
                value={maxOutputTokens}
                onChange={(e) => setMaxOutputTokens(e.target.value)}
                placeholder={`${outputTokensDefault} (default)`}
              />
            </label>
            <label className="flex flex-col gap-1.5 text-sm text-slate-700">
              Max citations per claim
              <Input
                type="number"
                min={2}
                max={20}
                value={maxCitations}
                onChange={(e) => setMaxCitations(e.target.value)}
                placeholder="6 (default)"
              />
            </label>
          </div>
          <p className="text-xs text-slate-400 -mt-2">
            Safety caps for the Insight-generation call — leave blank to use the provider default. Raising or
            lowering these can&rsquo;t break anything; both are hard ceilings, not predictions of typical usage.
          </p>

          {formError && <p className="text-sm text-red-600">{formError}</p>}
          {success && (
            <p className="text-sm text-emerald-700 flex items-center gap-1">
              <Badge tone="emerald">Saved</Badge>
            </p>
          )}

          <Button type="submit" disabled={submitting} className="self-start">
            {submitting ? "Saving…" : "Save"}
          </Button>
        </form>
      </Card>
    </div>
  );
}

export default function LlmSettingsPage() {
  return (
    <RequireAuth>
      <LlmSettings />
    </RequireAuth>
  );
}
