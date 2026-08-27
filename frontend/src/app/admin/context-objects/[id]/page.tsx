"use client";

import { useState, type FormEvent } from "react";
import { useParams } from "next/navigation";
import useSWR from "swr";
import { Sparkles, Check, Trash2, FlaskConical, Plus, Zap } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import { InsightTriggersPanel } from "@/components/InsightTriggersPanel";
import {
  PageHeader,
  Card,
  SectionTitle,
  Badge,
  EmptyState,
  Button,
  Input,
  Select,
  Textarea,
  ConfidenceBar,
} from "@/components/ui";
import {
  api,
  fetcher,
  ApiError,
  type ContextObjectRecord,
  type RelationshipRecord,
  type RelationshipPromptTest,
  type Application,
  type ApplicationInstance,
  type ConnectorRecord,
  type ContextObjectAttributeRecord,
  type GenerateInsightResult,
} from "@/lib/api";

const TRAVERSE_LABELS: Record<string, string> = {
  always: "Checked every time",
  on_breach_risk: "Checked only when an SLA-breach risk is flagged",
  last_24h: "Checked only for activity in the last 24 hours",
};

function traverseLabel(condition: string | null): string {
  if (!condition) return "Checked every time";
  return TRAVERSE_LABELS[condition] ?? `Checked when: ${condition}`;
}

interface PickableRecord {
  id: string;
  label: string;
}

function RelationshipRow({
  relationship,
  contextObjectId,
  sourceType,
  pickableRecords,
  onChange,
}: {
  relationship: RelationshipRecord;
  contextObjectId: number;
  sourceType: "application" | "connector";
  pickableRecords: PickableRecord[];
  onChange: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [promptDraft, setPromptDraft] = useState(relationship.reasoning_prompt ?? "");
  const [savingPrompt, setSavingPrompt] = useState(false);

  const [testRecordIdOverride, setTestRecordIdOverride] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<RelationshipPromptTest | null>(null);
  const [testError, setTestError] = useState<string | null>(null);
  const [testing, setTesting] = useState(false);

  const [insightResult, setInsightResult] = useState<GenerateInsightResult | null>(null);
  const [insightError, setInsightError] = useState<string | null>(null);
  const [generatingInsight, setGeneratingInsight] = useState(false);

  // pickableRecords loads asynchronously and can still be empty on this
  // row's first render (if the relationships fetch resolves before the
  // instances/records fetch) — computing the default fresh on every
  // render, instead of freezing it in useState's initializer, avoids
  // getting permanently stuck on "" from that race (the dropdown would
  // visually show the first option either way, but the underlying value
  // stayed empty, so handleTest's `if (!testRecordId) return` silently
  // no-opped on click).
  const testRecordId =
    testRecordIdOverride ?? (pickableRecords[0] ? pickableRecords[0].id : "");

  const confirmed = relationship.confirmed_at !== null;
  const promptDirty = promptDraft !== (relationship.reasoning_prompt ?? "");

  const { data: estimate } = useSWR(
    confirmed && relationship.reasoning_prompt && testRecordId
      ? ["estimate-prompt", contextObjectId, relationship.id, testRecordId]
      : null,
    () =>
      api.estimateRelationshipPrompt(
        contextObjectId,
        relationship.id,
        sourceType === "application" ? Number(testRecordId) : testRecordId
      )
  );

  async function handleConfirm() {
    setBusy(true);
    try {
      await api.confirmRelationship(relationship.id);
      onChange();
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete() {
    setBusy(true);
    try {
      await api.deleteRelationship(relationship.id);
      onChange();
    } finally {
      setBusy(false);
    }
  }

  async function handleSavePrompt() {
    setSavingPrompt(true);
    try {
      await api.updateRelationship(relationship.id, { reasoning_prompt: promptDraft || null });
      onChange();
    } finally {
      setSavingPrompt(false);
    }
  }

  async function handleTest() {
    setTestError(null);
    setTestResult(null);
    if (!testRecordId) return;
    setTesting(true);
    try {
      const result = await api.testRelationshipPrompt(
        contextObjectId,
        relationship.id,
        sourceType === "application" ? Number(testRecordId) : testRecordId
      );
      setTestResult(result);
    } catch (err) {
      setTestError(err instanceof ApiError ? err.message : "Test failed");
    } finally {
      setTesting(false);
    }
  }

  async function handleGenerateInsight() {
    setInsightError(null);
    setInsightResult(null);
    if (!testRecordId) return;
    setGeneratingInsight(true);
    try {
      const result = await api.generateInsight(
        contextObjectId,
        relationship.id,
        sourceType === "application" ? Number(testRecordId) : testRecordId
      );
      setInsightResult(result);
    } catch (err) {
      setInsightError(err instanceof ApiError ? err.message : "Insight generation failed");
    } finally {
      setGeneratingInsight(false);
    }
  }

  return (
    <div className="border border-slate-200/80 rounded-lg p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-sm font-semibold text-slate-900">→ {relationship.related_object_name}</p>
          <p className="text-xs text-slate-500 mt-0.5">{traverseLabel(relationship.traverse_condition)}</p>
          {relationship.suggested_by === "ai" && (
            <div className="flex items-center gap-2 mt-1.5">
              <span className="inline-flex items-center gap-1 text-xs text-indigo-700">
                <Sparkles size={11} />
                AI-suggested match
              </span>
              {relationship.confidence !== null && <ConfidenceBar value={relationship.confidence} />}
            </div>
          )}
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <Badge tone={confirmed ? "emerald" : "amber"}>
            {confirmed ? "Linked" : "Needs confirmation"}
          </Badge>
          {!confirmed && (
            <Button variant="secondary" onClick={handleConfirm} disabled={busy}>
              <Check size={14} />
              Confirm
            </Button>
          )}
          <Button variant="ghost" onClick={handleDelete} disabled={busy}>
            <Trash2 size={14} />
          </Button>
        </div>
      </div>

      <div className="mt-3.5">
        <p className="text-xs font-semibold text-slate-500 mb-1.5">
          What should be checked using this connection?
        </p>
        <Textarea
          value={promptDraft}
          onChange={(e) => setPromptDraft(e.target.value)}
          placeholder="e.g. Flag if the invoice unit_price differs from the contract's negotiated rate"
          rows={2}
          className="w-full"
        />
        {promptDirty && (
          <Button
            variant="secondary"
            onClick={handleSavePrompt}
            disabled={savingPrompt}
            className="mt-2 text-xs py-1.5"
          >
            {savingPrompt ? "Saving…" : "Save prompt"}
          </Button>
        )}
      </div>

      {confirmed && pickableRecords.length > 0 && (
        <div className="mt-3 pt-3 border-t border-slate-100">
          <div className="flex items-center gap-2">
            <Select
              value={testRecordId}
              onChange={(e) => setTestRecordIdOverride(e.target.value)}
              className="text-xs py-1.5"
            >
              {pickableRecords.map((record) => (
                <option key={record.id} value={record.id}>
                  {record.label}
                </option>
              ))}
            </Select>
            <Button
              variant="secondary"
              onClick={handleTest}
              disabled={testing || !relationship.reasoning_prompt}
              className="text-xs py-1.5"
            >
              <FlaskConical size={13} />
              {testing ? "Testing…" : "Test prompt"}
            </Button>
            <Button
              variant="secondary"
              onClick={handleGenerateInsight}
              disabled={generatingInsight || !relationship.reasoning_prompt}
              className="text-xs py-1.5"
            >
              <Zap size={13} />
              {generatingInsight ? "Generating…" : "Generate Insight"}
            </Button>
          </div>
          {!relationship.reasoning_prompt && (
            <p className="text-xs text-slate-400 mt-1.5">Write a prompt above, then test it here.</p>
          )}
          {estimate?.estimated_input_tokens != null && (
            <p className="text-xs text-slate-400 mt-1.5">
              ~<span className="font-medium text-slate-600 tabular-nums">{estimate.estimated_input_tokens.toLocaleString()}</span>{" "}
              input tokens estimated for this record
            </p>
          )}
          <p className="text-[11px] font-mono text-slate-400 mt-1.5 break-all">{relationship.join_condition}</p>
        </div>
      )}
      {!confirmed && <p className="text-xs text-slate-400 mt-3">Confirm this relationship to test it.</p>}

      {testError && <p className="text-xs text-red-600 mt-2">{testError}</p>}

      {testResult && (
        <div className="mt-2.5">
          <div className="bg-indigo-50 border border-indigo-100 rounded-md p-3 text-sm text-slate-800">
            {testResult.answer}
          </div>
          <p className="text-xs text-slate-400 mt-1.5">
            Based on {testResult.related_records.length} related record
            {testResult.related_records.length === 1 ? "" : "s"}
            {testResult.related_records.length === 0 && " (none found)"}
          </p>
        </div>
      )}

      {insightError && <p className="text-xs text-red-600 mt-2">{insightError}</p>}

      {insightResult && insightResult.verified && (
        <div className="mt-2.5 bg-emerald-50 border border-emerald-200 rounded-md p-3">
          <p className="text-xs font-semibold text-emerald-700 mb-1">✓ Verified — saved to Insights</p>
          <p className="text-sm text-slate-800">{insightResult.insight.claim}</p>
          <Badge tone={insightResult.insight.severity === "high" ? "red" : "neutral"}>
            {insightResult.insight.severity}
          </Badge>
        </div>
      )}

      {insightResult && !insightResult.verified && (
        <div className="mt-2.5 bg-amber-50 border border-amber-200 rounded-md p-3">
          <p className="text-xs font-semibold text-amber-700 mb-1">✗ Rejected — not saved</p>
          <p className="text-sm text-slate-800">{insightResult.reason}</p>
          {insightResult.draft && (
            <p className="text-xs text-slate-500 mt-1.5 italic">
              The model&apos;s (unverified) claim: &ldquo;{insightResult.draft.claim}&rdquo;
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function ContextObjectDetail() {
  const params = useParams();
  const contextObjectId = Number(params.id);

  const { data: contextObject, mutate: mutateContextObject } = useSWR<ContextObjectRecord>(
    `/context-objects/${contextObjectId}`,
    fetcher
  );
  const { data: relationships, mutate: mutateRelationships } = useSWR<RelationshipRecord[]>(
    `/context-objects/${contextObjectId}/relationships`,
    fetcher
  );
  const { data: applications } = useSWR<Application[]>("/applications", fetcher);
  const { data: connectors } = useSWR<ConnectorRecord[]>("/connectors", fetcher);
  const { data: instances } = useSWR<ApplicationInstance[]>(
    contextObject?.source_type === "application"
      ? `/applications/${contextObject.source_id}/instances`
      : null,
    fetcher
  );
  const realInstances = (instances ?? []).filter((i) => !i.is_test).sort((a, b) => b.id - a.id);

  // Connector-backed objects have no ApplicationInstance to pick from —
  // their real records (from the connector's own fixture data) fill the
  // same "which real record to test with" role instead.
  const { data: connectorRecords } = useSWR<Record<string, string | number>[]>(
    contextObject?.source_type === "connector" ? `/context-objects/${contextObjectId}/sample-records` : null,
    fetcher
  );

  const pickableRecords: PickableRecord[] =
    contextObject?.source_type === "application"
      ? realInstances.map((inst) => ({ id: String(inst.id), label: `Instance #${inst.id} (${inst.state})` }))
      : (connectorRecords ?? []).map((record, index) => {
          // `_record_id` is guaranteed metadata (see sample_context_object_records)
          // — survives regardless of whether "id" itself was ever selected as
          // a reasoning attribute. Falls back to the row index only if it's
          // somehow still missing (a stale cached response), so the picker
          // never regresses to colliding empty-string keys.
          const id = record._record_id ? String(record._record_id) : `row-${index}`;
          const secondaryKey = Object.keys(record).find(
            (k) => !k.startsWith("_") && typeof record[k] === "string"
          );
          const secondary = secondaryKey ? String(record[secondaryKey]) : null;
          return { id, label: secondary ?? id };
        });

  // The source's real field/attribute vocabulary — the only valid
  // identity_key choices (same rule the backend enforces on PATCH) and the
  // same list the Attributes card below picks from.
  const { data: identityKeyOptions } = useSWR<string[]>(
    `/context-objects/${contextObjectId}/available-attributes`,
    fetcher
  );

  const [nameDraft, setNameDraft] = useState<string | null>(null);
  const [identityKeyDraft, setIdentityKeyDraft] = useState<string | null>(null);
  const [savingDefinition, setSavingDefinition] = useState(false);
  const [definitionError, setDefinitionError] = useState<string | null>(null);

  const [selfPromptDraft, setSelfPromptDraft] = useState<string | null>(null);
  const [savingSelfPrompt, setSavingSelfPrompt] = useState(false);
  const [selfRecordIdOverride, setSelfRecordIdOverride] = useState<string | null>(null);
  const [selfInsightResult, setSelfInsightResult] = useState<GenerateInsightResult | null>(null);
  const [selfInsightError, setSelfInsightError] = useState<string | null>(null);
  const [generatingSelfInsight, setGeneratingSelfInsight] = useState(false);

  const nameValue = nameDraft ?? contextObject?.name ?? "";
  const identityKeyValue = identityKeyDraft ?? contextObject?.identity_key ?? "";
  const definitionDirty =
    (nameDraft !== null && nameDraft !== contextObject?.name) ||
    (identityKeyDraft !== null && identityKeyDraft !== contextObject?.identity_key);

  async function handleSaveDefinition(e: FormEvent) {
    e.preventDefault();
    if (!definitionDirty) return;
    setDefinitionError(null);
    setSavingDefinition(true);
    try {
      await api.updateContextObject(contextObjectId, {
        name: nameDraft ?? undefined,
        identity_key: identityKeyDraft ?? undefined,
      });
      setNameDraft(null);
      setIdentityKeyDraft(null);
      mutateContextObject();
    } catch (err) {
      setDefinitionError(err instanceof ApiError ? err.message : "Failed to save");
    } finally {
      setSavingDefinition(false);
    }
  }

  const selfPromptValue = selfPromptDraft ?? contextObject?.self_reasoning_prompt ?? "";
  const selfPromptDirty = selfPromptDraft !== null && selfPromptDraft !== (contextObject?.self_reasoning_prompt ?? "");
  const selfRecordId = selfRecordIdOverride ?? (pickableRecords[0] ? pickableRecords[0].id : "");

  async function handleSaveSelfPrompt() {
    setSavingSelfPrompt(true);
    try {
      await api.updateContextObject(contextObjectId, { self_reasoning_prompt: selfPromptValue });
      setSelfPromptDraft(null);
      mutateContextObject();
    } finally {
      setSavingSelfPrompt(false);
    }
  }

  async function handleGenerateSelfInsight() {
    setSelfInsightError(null);
    setSelfInsightResult(null);
    if (!selfRecordId) return;
    setGeneratingSelfInsight(true);
    try {
      const result = await api.generateSelfInsight(
        contextObjectId,
        contextObject?.source_type === "application" ? Number(selfRecordId) : selfRecordId
      );
      setSelfInsightResult(result);
    } catch (err) {
      setSelfInsightError(err instanceof ApiError ? err.message : "Insight generation failed");
    } finally {
      setGeneratingSelfInsight(false);
    }
  }

  // Which attributes matter for this object's reasoning, and what each one
  // means. Opt-in: an empty selection means "show everything the source
  // already allows," so this never has to be configured before an object
  // works — it's a refinement, not a gate.
  const { data: selectedAttributes, mutate: mutateSelectedAttributes } = useSWR<
    ContextObjectAttributeRecord[]
  >(`/context-objects/${contextObjectId}/attributes`, fetcher);
  const [attributesDraft, setAttributesDraft] = useState<Record<string, string> | null>(null);
  const [savingAttributes, setSavingAttributes] = useState(false);

  const savedAttributes: Record<string, string> = Object.fromEntries(
    (selectedAttributes ?? []).map((a) => [a.attribute_name, a.description ?? ""])
  );
  const currentAttributes = attributesDraft ?? savedAttributes;
  const attributesDirty =
    attributesDraft !== null &&
    JSON.stringify(Object.entries(currentAttributes).sort()) !==
      JSON.stringify(Object.entries(savedAttributes).sort());

  function toggleAttribute(name: string) {
    const next = { ...currentAttributes };
    if (name in next) delete next[name];
    else next[name] = "";
    setAttributesDraft(next);
  }

  function updateAttributeDescription(name: string, description: string) {
    setAttributesDraft({ ...currentAttributes, [name]: description });
  }

  async function handleSaveAttributes() {
    setSavingAttributes(true);
    try {
      await api.setContextObjectAttributes(
        contextObjectId,
        Object.entries(currentAttributes).map(([attribute_name, description]) => ({
          attribute_name,
          description: description || undefined,
        }))
      );
      setAttributesDraft(null);
      mutateSelectedAttributes();
    } finally {
      setSavingAttributes(false);
    }
  }

  const [suggesting, setSuggesting] = useState(false);
  const [suggestMessage, setSuggestMessage] = useState<string | null>(null);

  const [showForm, setShowForm] = useState(false);
  const [relatedObjectName, setRelatedObjectName] = useState("");
  const [joinCondition, setJoinCondition] = useState("");
  const [traverseCondition, setTraverseCondition] = useState("always");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const sourceApplication = applications?.find((a) => a.id === contextObject?.source_id);
  const sourceConnector = connectors?.find((c) => c.id === contextObject?.source_id);
  const sourceName =
    contextObject?.source_type === "application"
      ? sourceApplication?.name
      : sourceConnector?.name;

  async function handleSuggest() {
    setSuggesting(true);
    setSuggestMessage(null);
    try {
      const created = await api.suggestRelationships(contextObjectId);
      setSuggestMessage(
        created.length === 0
          ? "No new suggestions — either nothing overlaps, or every other object already has a relationship here."
          : `${created.length} new relationship${created.length === 1 ? "" : "s"} suggested below — review, write what to check, and confirm.`
      );
      mutateRelationships();
    } finally {
      setSuggesting(false);
    }
  }

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    setSubmitting(true);
    try {
      await api.createRelationship(contextObjectId, {
        related_object_name: relatedObjectName,
        join_condition: joinCondition,
        traverse_condition: traverseCondition || undefined,
      });
      setRelatedObjectName("");
      setJoinCondition("");
      setShowForm(false);
      mutateRelationships();
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "Failed to create relationship");
    } finally {
      setSubmitting(false);
    }
  }

  if (!contextObject) return <p className="text-sm text-slate-400">Loading…</p>;

  return (
    <div className="max-w-3xl">
      <PageHeader
        title={contextObject.name}
        description={`Wraps ${sourceName ?? `${contextObject.source_type} #${contextObject.source_id}`}`}
      />

      <Card className="mb-6">
        <SectionTitle>Definition</SectionTitle>
        <form onSubmit={handleSaveDefinition} className="flex items-center gap-2">
          <Input
            value={nameValue}
            onChange={(e) => setNameDraft(e.target.value)}
            className="flex-1"
          />
          <Select
            value={identityKeyValue}
            onChange={(e) => setIdentityKeyDraft(e.target.value)}
            className="flex-1"
          >
            <option value="">Identity key…</option>
            {(identityKeyOptions ?? []).map((field) => (
              <option key={field} value={field}>
                {field}
              </option>
            ))}
          </Select>
          {definitionDirty && (
            <Button type="submit" variant="secondary" disabled={savingDefinition}>
              <Check size={14} />
              {savingDefinition ? "Saving…" : "Save"}
            </Button>
          )}
        </form>
        {definitionError && <p className="text-sm text-red-600 mt-2">{definitionError}</p>}
        <p className="text-xs text-slate-400 mt-2">
          Which source this wraps can&apos;t be changed after creation — delete and recreate if it
          needs to be different.
        </p>
      </Card>

      <Card className="mb-6">
        <SectionTitle>Self-check</SectionTitle>
        <p className="text-xs text-slate-400 mb-3">
          Check this object&apos;s own fields against each other — no related object needed. E.g.
          &ldquo;flag if seats_active is meaningfully below seat_count.&rdquo;
        </p>
        <Textarea
          value={selfPromptValue}
          onChange={(e) => setSelfPromptDraft(e.target.value)}
          placeholder="e.g. Flag if seats_active is meaningfully below seat_count and state how many seats are unused"
          rows={2}
          className="w-full"
        />
        {selfPromptDirty && (
          <Button
            variant="secondary"
            onClick={handleSaveSelfPrompt}
            disabled={savingSelfPrompt}
            className="mt-2 text-xs py-1.5"
          >
            {savingSelfPrompt ? "Saving…" : "Save prompt"}
          </Button>
        )}

        {pickableRecords.length > 0 && (
          <div className="mt-3 pt-3 border-t border-slate-100">
            <div className="flex items-center gap-2">
              <Select
                value={selfRecordId}
                onChange={(e) => setSelfRecordIdOverride(e.target.value)}
                className="text-xs py-1.5"
              >
                {pickableRecords.map((record) => (
                  <option key={record.id} value={record.id}>
                    {record.label}
                  </option>
                ))}
              </Select>
              <Button
                variant="secondary"
                onClick={handleGenerateSelfInsight}
                disabled={generatingSelfInsight || !contextObject?.self_reasoning_prompt}
                className="text-xs py-1.5"
              >
                <Zap size={13} />
                {generatingSelfInsight ? "Generating…" : "Generate Self-Insight"}
              </Button>
            </div>
            {!contextObject?.self_reasoning_prompt && (
              <p className="text-xs text-slate-400 mt-1.5">Write a prompt above, then generate here.</p>
            )}
          </div>
        )}

        {selfInsightError && <p className="text-xs text-red-600 mt-2">{selfInsightError}</p>}

        {selfInsightResult && selfInsightResult.verified && (
          <div className="mt-2.5 bg-emerald-50 border border-emerald-200 rounded-md p-3">
            <p className="text-xs font-semibold text-emerald-700 mb-1">✓ Verified — saved to Insights</p>
            <p className="text-sm text-slate-800">{selfInsightResult.insight.claim}</p>
            <Badge tone={selfInsightResult.insight.severity === "high" ? "red" : "neutral"}>
              {selfInsightResult.insight.severity}
            </Badge>
          </div>
        )}

        {selfInsightResult && !selfInsightResult.verified && (
          <div className="mt-2.5 bg-amber-50 border border-amber-200 rounded-md p-3">
            <p className="text-xs font-semibold text-amber-700 mb-1">✗ Rejected — not saved</p>
            <p className="text-sm text-slate-800">{selfInsightResult.reason}</p>
            {selfInsightResult.draft && (
              <p className="text-xs text-slate-500 mt-1.5 italic">
                The model&apos;s (unverified) claim: &ldquo;{selfInsightResult.draft.claim}&rdquo;
              </p>
            )}
          </div>
        )}
      </Card>

      <Card className="mb-6">
        <div className="flex items-center justify-between mb-1">
          <SectionTitle>Attributes for reasoning</SectionTitle>
          {attributesDirty && (
            <Button variant="secondary" onClick={handleSaveAttributes} disabled={savingAttributes}>
              <Check size={14} />
              {savingAttributes ? "Saving…" : "Save attributes"}
            </Button>
          )}
        </div>
        <p className="text-xs text-slate-400 mb-3">
          Which fields matter for this object&apos;s reasoning, and what they mean — shown to the
          reasoning LLM alongside their values. Leave nothing selected to expose everything the
          source already allows, unfiltered.
        </p>
        <div className="flex flex-col gap-1">
          {(identityKeyOptions ?? []).map((attr) => {
            const checked = attr in currentAttributes;
            return (
              <div key={attr} className="flex items-start gap-2.5 py-1">
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={() => toggleAttribute(attr)}
                  className="accent-indigo-600 mt-2.5"
                />
                <div className="flex-1">
                  <p className="font-mono text-xs text-slate-700 py-1.5">{attr}</p>
                  {checked && (
                    <Input
                      placeholder="What does this field mean? (optional)"
                      value={currentAttributes[attr]}
                      onChange={(e) => updateAttributeDescription(attr, e.target.value)}
                      className="w-full text-xs py-1.5 mb-1"
                    />
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </Card>

      <Card>
        <div className="flex items-center justify-between mb-1">
          <SectionTitle>Relationships ({relationships?.length ?? 0})</SectionTitle>
          <div className="flex items-center gap-2">
            <Button variant="secondary" onClick={handleSuggest} disabled={suggesting}>
              <Sparkles size={14} />
              {suggesting ? "Suggesting…" : "Suggest relationships"}
            </Button>
            <Button onClick={() => setShowForm((v) => !v)}>
              <Plus size={14} />
              Add manually
            </Button>
          </div>
        </div>
        <p className="text-xs text-slate-400 mb-3">
          Each connection to another Context Object, and what to check using it.
        </p>

        {suggestMessage && <p className="text-xs text-slate-500 mb-3">{suggestMessage}</p>}

        {showForm && (
          <form onSubmit={handleCreate} className="flex flex-col gap-2 mb-4 bg-slate-50 rounded-lg p-3">
            <div className="flex gap-2">
              <Input
                placeholder="Related object name (e.g. Purchase_Order)"
                value={relatedObjectName}
                onChange={(e) => setRelatedObjectName(e.target.value)}
                className="flex-1"
                autoFocus
                required
              />
              <Input
                placeholder="Join condition (e.g. invoice.po_number = purchase_order.po_number)"
                value={joinCondition}
                onChange={(e) => setJoinCondition(e.target.value)}
                className="flex-[2]"
                required
              />
              <Input
                list="traverse-condition-options"
                placeholder="always"
                value={traverseCondition}
                onChange={(e) => setTraverseCondition(e.target.value)}
                className="w-40"
              />
              <datalist id="traverse-condition-options">
                <option value="always" />
                <option value="on_breach_risk" />
                <option value="last_24h" />
              </datalist>
              <Button type="submit" disabled={submitting}>
                {submitting ? "Adding…" : "Add"}
              </Button>
            </div>
            {formError && <p className="text-sm text-red-600">{formError}</p>}
          </form>
        )}

        <div className="flex flex-col gap-2.5">
          {relationships?.map((rel) => (
            <RelationshipRow
              key={rel.id}
              relationship={rel}
              contextObjectId={contextObjectId}
              sourceType={contextObject.source_type}
              pickableRecords={pickableRecords}
              onChange={mutateRelationships}
            />
          ))}
          {relationships?.length === 0 && (
            <EmptyState>
              No relationships yet — click &quot;Suggest relationships&quot; or add one manually.
            </EmptyState>
          )}
        </div>
      </Card>

      <InsightTriggersPanel contextObjectId={contextObjectId} />
    </div>
  );
}

export default function ContextObjectDetailPage() {
  return (
    <RequireAuth>
      <ContextObjectDetail />
    </RequireAuth>
  );
}
