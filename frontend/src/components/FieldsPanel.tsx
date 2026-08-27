"use client";

import { useState, type FormEvent } from "react";
import useSWR from "swr";
import { Plus, Asterisk, Pencil, Check, X, Copy } from "lucide-react";
import { api, fetcher, ApiError, type FieldDefinition, type StandardField } from "@/lib/api";
import { Card, SectionTitle, Badge, EmptyState, Button, Input, Select } from "@/components/ui";

const TYPE_TONES = { string: "indigo", number: "amber", date: "emerald" } as const;

function FieldRow({
  field,
  onSaved,
}: {
  field: FieldDefinition;
  onSaved: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [prompt, setPrompt] = useState(field.extraction_prompt ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSave() {
    setError(null);
    setSaving(true);
    try {
      await api.updateField(field.application_id, field.id, { extraction_prompt: prompt || undefined });
      setEditing(false);
      onSaved();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save");
    } finally {
      setSaving(false);
    }
  }

  if (editing) {
    return (
      <div className="px-3 py-2.5 rounded-lg bg-slate-50 flex flex-col gap-2">
        <div className="flex items-center gap-2.5">
          <span className="font-mono text-xs text-slate-800">{field.field_name}</span>
          <Badge tone={TYPE_TONES[field.field_type as keyof typeof TYPE_TONES] ?? "neutral"}>
            {field.field_type}
          </Badge>
        </div>
        <Input
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="Extraction prompt — e.g. 'check the letterhead'"
          autoFocus
        />
        {error && <p className="text-xs text-red-600">{error}</p>}
        <div className="flex items-center gap-2">
          <Button onClick={handleSave} disabled={saving}>
            <Check size={13} strokeWidth={2.5} />
            Save
          </Button>
          <Button
            variant="secondary"
            onClick={() => {
              setPrompt(field.extraction_prompt ?? "");
              setEditing(false);
              setError(null);
            }}
          >
            <X size={13} strokeWidth={2.5} />
            Cancel
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex items-center justify-between px-3 py-2 rounded-lg hover:bg-slate-50 group">
      <div className="flex items-center gap-2.5">
        <span className="font-mono text-xs text-slate-800">{field.field_name}</span>
        {field.is_required && <Asterisk size={11} className="text-red-400" strokeWidth={2.5} />}
        {field.is_duplicate_match_field && (
          <span title="Counts toward duplicate detection">
            <Copy size={11} className="text-indigo-400" strokeWidth={2.5} />
          </span>
        )}
      </div>
      <div className="flex items-center gap-2.5">
        {field.extraction_prompt && (
          <span className="text-xs text-slate-400 max-w-xs truncate" title={field.extraction_prompt}>
            {field.extraction_prompt}
          </span>
        )}
        <Badge tone={TYPE_TONES[field.field_type as keyof typeof TYPE_TONES] ?? "neutral"}>
          {field.field_type}
        </Badge>
        <button
          onClick={() => setEditing(true)}
          className="text-slate-300 hover:text-indigo-600 opacity-0 group-hover:opacity-100 transition-opacity cursor-pointer"
          title="Edit extraction prompt"
        >
          <Pencil size={13} strokeWidth={2} />
        </button>
      </div>
    </div>
  );
}

export function FieldsPanel({ applicationId }: { applicationId: number }) {
  const { data: fields, mutate } = useSWR<FieldDefinition[]>(
    `/applications/${applicationId}/fields`,
    fetcher
  );
  const { data: standardFields } = useSWR<StandardField[]>("/standard-fields", fetcher);

  const [mode, setMode] = useState<"custom" | "standard">("custom");
  const [standardFieldId, setStandardFieldId] = useState<number | "">("");
  const [fieldName, setFieldName] = useState("");
  const [fieldType, setFieldType] = useState("string");
  const [isRequired, setIsRequired] = useState(false);
  const [isDuplicateMatchField, setIsDuplicateMatchField] = useState(false);
  const [extractionPrompt, setExtractionPrompt] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await api.createField(applicationId, {
        standard_field_id: mode === "standard" && standardFieldId !== "" ? Number(standardFieldId) : undefined,
        field_name: mode === "custom" ? fieldName : undefined,
        field_type: mode === "custom" ? fieldType : undefined,
        is_required: isRequired,
        is_duplicate_match_field: isDuplicateMatchField,
        extraction_prompt: extractionPrompt || undefined,
      });
      setFieldName("");
      setExtractionPrompt("");
      setStandardFieldId("");
      setIsRequired(false);
      setIsDuplicateMatchField(false);
      mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add field");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card>
      <SectionTitle>Fields ({fields?.length ?? 0})</SectionTitle>

      <div className="flex flex-col gap-1.5 mb-4">
        {fields?.map((f) => (
          <FieldRow key={f.id} field={f} onSaved={() => mutate()} />
        ))}
        {fields?.length === 0 && <EmptyState>No fields defined yet.</EmptyState>}
      </div>

      <form onSubmit={handleSubmit} className="flex flex-col gap-2.5 border-t border-slate-100 pt-4">
        <div className="flex gap-4 text-xs text-slate-600">
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input type="radio" checked={mode === "custom"} onChange={() => setMode("custom")} />
            Custom field
          </label>
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input type="radio" checked={mode === "standard"} onChange={() => setMode("standard")} />
            Pin to standard field
          </label>
        </div>

        {mode === "custom" ? (
          <div className="flex gap-2">
            <Input
              placeholder="field_name"
              value={fieldName}
              onChange={(e) => setFieldName(e.target.value)}
              className="flex-1"
              required
            />
            <Select value={fieldType} onChange={(e) => setFieldType(e.target.value)}>
              <option value="string">string</option>
              <option value="number">number</option>
              <option value="date">date</option>
            </Select>
          </div>
        ) : (
          <Select
            value={standardFieldId}
            onChange={(e) => setStandardFieldId(e.target.value ? Number(e.target.value) : "")}
            required
          >
            <option value="">Select a standard field…</option>
            {standardFields?.map((sf) => (
              <option key={sf.id} value={sf.id}>
                {sf.name} ({sf.field_type})
              </option>
            ))}
          </Select>
        )}

        <Input
          placeholder="Extraction prompt (optional) — e.g. 'check the letterhead'"
          value={extractionPrompt}
          onChange={(e) => setExtractionPrompt(e.target.value)}
        />

        <div className="flex gap-4">
          <label className="flex items-center gap-1.5 text-xs text-slate-600 cursor-pointer">
            <input type="checkbox" checked={isRequired} onChange={(e) => setIsRequired(e.target.checked)} />
            Required
          </label>
          <label className="flex items-center gap-1.5 text-xs text-slate-600 cursor-pointer">
            <input
              type="checkbox"
              checked={isDuplicateMatchField}
              onChange={(e) => setIsDuplicateMatchField(e.target.checked)}
            />
            Count toward duplicate detection
          </label>
        </div>

        {error && <p className="text-xs text-red-600">{error}</p>}

        <Button type="submit" disabled={submitting} className="self-start">
          <Plus size={14} strokeWidth={2.5} />
          Add field
        </Button>
      </form>
    </Card>
  );
}
