"use client";

import { useState, type FormEvent } from "react";
import useSWR from "swr";
import { Plus, ArrowRight, Trash2 } from "lucide-react";
import {
  api,
  fetcher,
  ApiError,
  type FieldDefinition,
  type ContextObjectRecord,
  type InsightResolutionTrigger,
} from "@/lib/api";
import { Card, SectionTitle, EmptyState, Button, Select, Input, Badge } from "@/components/ui";

type MappingRow = { target: string; source: string };

const SPECIAL_FORMS = ["$claim", "$computation.result", "$citations.<field_name>"];

function compileMapping(rows: MappingRow[]): Record<string, string> {
  const mapping: Record<string, string> = {};
  for (const row of rows) {
    if (row.target.trim() && row.source.trim()) {
      mapping[row.target.trim()] = row.source.trim();
    }
  }
  return mapping;
}

function TriggerRow({
  trigger,
  contextObjects,
  onDelete,
}: {
  trigger: InsightResolutionTrigger;
  contextObjects: ContextObjectRecord[];
  onDelete: (id: number) => void;
}) {
  const target = contextObjects.find((c) => c.id === trigger.target_context_object_id);
  const targetName = target?.name ?? `Context Object #${trigger.target_context_object_id}`;
  const mappingEntries = Object.entries(trigger.field_mapping);

  return (
    <div className="flex items-center justify-between px-3 py-2.5 rounded-lg hover:bg-slate-50 group">
      <div className="flex flex-col gap-1">
        <div className="flex items-center gap-2 text-sm text-slate-800">
          <span className="text-slate-500">On resolve</span>
          <ArrowRight size={13} className="text-slate-300" />
          <span className="font-medium">create {targetName}</span>
          {target?.source_type === "connector" && (
            <Badge tone="amber">writes to connector — not yet supported</Badge>
          )}
        </div>
        {mappingEntries.length > 0 && (
          <p className="font-mono text-xs text-slate-400">
            {mappingEntries.map(([target, source]) => `${target} ← ${source}`).join("  ·  ")}
          </p>
        )}
      </div>
      <button
        onClick={() => onDelete(trigger.id)}
        className="opacity-0 group-hover:opacity-100 text-slate-400 hover:text-red-600 transition-opacity"
        title="Delete trigger"
      >
        <Trash2 size={13} />
      </button>
    </div>
  );
}

export function InsightTriggersPanel({ contextObjectId }: { contextObjectId: number }) {
  const { data: triggers, mutate } = useSWR<InsightResolutionTrigger[]>(
    `/context-objects/${contextObjectId}/insight-triggers`,
    () => api.listInsightTriggers(contextObjectId)
  );
  const { data: contextObjects } = useSWR<ContextObjectRecord[]>("/context-objects", fetcher);

  const [targetContextObjectId, setTargetContextObjectId] = useState("");
  const targetContextObject = contextObjects?.find((c) => String(c.id) === targetContextObjectId);
  const targetIsApplication = targetContextObject?.source_type === "application";
  const { data: targetFields } = useSWR<FieldDefinition[]>(
    targetIsApplication ? `/applications/${targetContextObject!.source_id}/fields` : null,
    fetcher
  );
  const [rows, setRows] = useState<MappingRow[]>([{ target: "", source: "" }]);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  function updateRow(index: number, patch: Partial<MappingRow>) {
    setRows((prev) => prev.map((r, i) => (i === index ? { ...r, ...patch } : r)));
  }

  function removeRow(index: number) {
    setRows((prev) => prev.filter((_, i) => i !== index));
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await api.createInsightTrigger(contextObjectId, {
        target_context_object_id: Number(targetContextObjectId),
        field_mapping: compileMapping(rows),
      });
      setTargetContextObjectId("");
      setRows([{ target: "", source: "" }]);
      mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add trigger");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDelete(triggerId: number) {
    setError(null);
    try {
      await api.deleteInsightTrigger(contextObjectId, triggerId);
      mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete trigger");
    }
  }

  return (
    <Card>
      <SectionTitle>Insight Triggers ({triggers?.length ?? 0})</SectionTitle>
      <p className="text-xs text-slate-400 mb-3">
        When an Insight generated from this Context Object is resolved (never disputed),
        automatically create an instance of whatever the target Context Object wraps — an
        Application, or (once supported) an external connector.
      </p>

      <div className="flex flex-col gap-1 mb-4">
        {triggers?.map((t) => (
          <TriggerRow
            key={t.id}
            trigger={t}
            contextObjects={contextObjects ?? []}
            onDelete={handleDelete}
          />
        ))}
        {triggers?.length === 0 && <EmptyState>No insight triggers defined yet.</EmptyState>}
      </div>

      <form onSubmit={handleSubmit} className="flex flex-col gap-2.5 border-t border-slate-100 pt-4">
        <div className="flex items-center gap-2">
          <span className="text-xs text-slate-500 shrink-0">On resolve, create instance of</span>
          <Select
            value={targetContextObjectId}
            onChange={(e) => setTargetContextObjectId(e.target.value)}
            className="flex-1"
            required
          >
            <option value="">target Context Object…</option>
            {contextObjects?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name} {c.source_type === "connector" ? "(connector)" : ""}
              </option>
            ))}
          </Select>
        </div>
        {targetContextObject?.source_type === "connector" && (
          <p className="text-xs text-amber-700 bg-amber-50 rounded-lg px-2.5 py-1.5">
            This target is connector-backed — writing into an external system isn&apos;t
            implemented yet. The trigger can be saved, but nothing will be created when it fires.
          </p>
        )}

        <div className="flex flex-col gap-1.5">
          <p className="text-xs text-slate-400">
            Field mapping — target field ← value. Value is either a plain field name on the
            record the Insight was generated from, or one of:{" "}
            <span className="font-mono">$claim</span>,{" "}
            <span className="font-mono">$computation.result</span>,{" "}
            <span className="font-mono">$citations.&lt;field_name&gt;</span> (a cited value by
            field name).
          </p>
          {rows.map((row, i) => (
            <div key={i} className="flex items-center gap-2">
              <Input
                list={`insight-target-fields-${contextObjectId}`}
                placeholder="target field"
                value={row.target}
                onChange={(e) => updateRow(i, { target: e.target.value })}
                className="flex-1 text-xs"
              />
              <datalist id={`insight-target-fields-${contextObjectId}`}>
                {targetFields?.map((f) => (
                  <option key={f.id} value={f.field_name} />
                ))}
              </datalist>
              <ArrowRight size={13} className="text-slate-300 shrink-0" />
              <Input
                list={`insight-special-forms-${contextObjectId}`}
                placeholder="value (field name, or $claim / $computation.result / $citations.field)"
                value={row.source}
                onChange={(e) => updateRow(i, { source: e.target.value })}
                className="flex-[2] text-xs"
              />
              <datalist id={`insight-special-forms-${contextObjectId}`}>
                {SPECIAL_FORMS.map((f) => (
                  <option key={f} value={f} />
                ))}
              </datalist>
              {rows.length > 1 && (
                <button
                  type="button"
                  onClick={() => removeRow(i)}
                  className="text-slate-400 hover:text-red-600 shrink-0"
                  title="Remove row"
                >
                  <Trash2 size={13} />
                </button>
              )}
            </div>
          ))}
          <Button
            type="button"
            variant="secondary"
            onClick={() => setRows((prev) => [...prev, { target: "", source: "" }])}
            className="self-start"
          >
            <Plus size={12} strokeWidth={2.5} />
            Add mapping row
          </Button>
        </div>

        {error && <p className="text-xs text-red-600">{error}</p>}
        <Button type="submit" disabled={submitting} className="self-start">
          <Plus size={14} strokeWidth={2.5} />
          Add trigger
        </Button>
      </form>
    </Card>
  );
}
