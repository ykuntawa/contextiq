"use client";

import { useState, type FormEvent } from "react";
import { useParams } from "next/navigation";
import useSWR from "swr";
import { Check, PlugZap, Database } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import { PageHeader, Card, SectionTitle, Badge, Button, Input, Select, EmptyState } from "@/components/ui";
import {
  api,
  fetcher,
  ApiError,
  type ConnectorRecord,
  type ConnectorType,
  type ConnectorTestResult,
  type ConnectorBrowseResult,
} from "@/lib/api";

function BrowseTable({ result }: { result: ConnectorBrowseResult }) {
  if (result.records.length === 0) {
    return <EmptyState>No records in this connector&apos;s fixture data.</EmptyState>;
  }
  const columns = Object.keys(result.records[0]);

  return (
    <div className="overflow-x-auto border border-slate-200 rounded-lg">
      <table className="min-w-full text-xs">
        <thead>
          <tr className="bg-slate-50 border-b border-slate-200">
            {columns.map((col) => (
              <th key={col} className="px-3 py-2 text-left font-mono font-medium text-slate-600 whitespace-nowrap">
                {col}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {result.records.map((record, i) => (
            <tr key={i} className="hover:bg-slate-50">
              {columns.map((col) => (
                <td key={col} className="px-3 py-2 text-slate-800 whitespace-nowrap">
                  {record[col] === null ? <span className="text-slate-300">—</span> : String(record[col])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ConnectorDetail() {
  const params = useParams();
  const connectorId = Number(params.id);

  const { data: connector, mutate } = useSWR<ConnectorRecord>(
    `/connectors/${connectorId}`,
    fetcher
  );
  const { data: types } = useSWR<ConnectorType[]>("/connectors/types", fetcher);

  const [nameDraft, setNameDraft] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [attributeDraft, setAttributeDraft] = useState<Set<string> | null>(null);
  const [savingAttributes, setSavingAttributes] = useState(false);

  const [testResult, setTestResult] = useState<ConnectorTestResult | null>(null);
  const [testError, setTestError] = useState<string | null>(null);
  const [testing, setTesting] = useState(false);

  const [objectTypeOverride, setObjectTypeOverride] = useState<string | null>(null);

  const typeInfo = types?.find((t) => t.type === connector?.type);
  // One Connector/credential can expose several object types (e.g.
  // Salesforce Cases *and* Deals) — everything below (attributes, test,
  // browse) is scoped to whichever one is currently selected, defaulting
  // to the first available once the system's types have loaded.
  const availableObjectTypes = typeInfo?.object_types ?? [];
  const selectedObjectType = objectTypeOverride ?? availableObjectTypes[0]?.key ?? null;

  function handleObjectTypeChange(next: string) {
    setObjectTypeOverride(next);
    setAttributeDraft(null);
    setTestResult(null);
    setTestError(null);
  }

  const { data: availableAttributes } = useSWR<string[]>(
    selectedObjectType
      ? `/connectors/${connectorId}/available-attributes?object_type=${selectedObjectType}`
      : null,
    fetcher
  );
  const { data: selectedAttributes, mutate: mutateSelected } = useSWR<string[]>(
    selectedObjectType ? `/connectors/${connectorId}/attributes?object_type=${selectedObjectType}` : null,
    fetcher
  );
  const { data: browseResult } = useSWR<ConnectorBrowseResult>(
    selectedObjectType ? ["connector-browse", connectorId, selectedObjectType] : null,
    () => api.browseConnector(connectorId, selectedObjectType!)
  );

  // currentSelection below falls back to selectedAttributes whenever
  // attributeDraft hasn't been touched yet — computed fresh on every
  // render, not frozen via useState/useEffect, so it can't get stuck on a
  // stale empty snapshot while selectedAttributes is still loading (same
  // fix as testInstanceId on the Context Object page).
  const nameValue = nameDraft ?? connector?.name ?? "";
  const nameDirty = nameDraft !== null && nameDraft !== connector?.name;

  const currentSelection = attributeDraft ?? new Set(selectedAttributes ?? []);
  const attributesDirty =
    selectedAttributes !== undefined &&
    (currentSelection.size !== selectedAttributes.length ||
      selectedAttributes.some((a) => !currentSelection.has(a)));

  async function handleSaveName(e: FormEvent) {
    e.preventDefault();
    if (!nameDirty) return;
    setError(null);
    setSaving(true);
    try {
      await api.updateConnector(connectorId, { name: nameValue });
      setNameDraft(null);
      mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save name");
    } finally {
      setSaving(false);
    }
  }

  function toggleAttribute(name: string) {
    const next = new Set(currentSelection);
    if (next.has(name)) next.delete(name);
    else next.add(name);
    setAttributeDraft(next);
  }

  async function handleSaveAttributes() {
    if (!selectedObjectType) return;
    setSavingAttributes(true);
    try {
      await api.setConnectorAttributes(connectorId, selectedObjectType, Array.from(currentSelection));
      setAttributeDraft(null);
      mutateSelected();
    } finally {
      setSavingAttributes(false);
    }
  }

  async function handleTest() {
    if (!selectedObjectType) return;
    setTestError(null);
    setTestResult(null);
    setTesting(true);
    try {
      const result = await api.testConnector(connectorId, selectedObjectType);
      setTestResult(result);
    } catch (err) {
      setTestError(err instanceof ApiError ? err.message : "Test failed");
    } finally {
      setTesting(false);
    }
  }

  if (!connector) return <p className="text-sm text-slate-400">Loading…</p>;

  return (
    <div className="max-w-2xl">
      <PageHeader
        title={connector.name}
        description={typeInfo?.label ?? connector.type}
      />

      <Card className="mb-6">
        <SectionTitle>Definition</SectionTitle>
        <div className="flex gap-2 flex-wrap mb-4">
          <Badge tone="neutral">type: {connector.type}</Badge>
          <Badge tone="neutral">simulated (fixture-backed, not a live connection)</Badge>
        </div>

        <form onSubmit={handleSaveName} className="flex items-center gap-2">
          <Input
            value={nameValue}
            onChange={(e) => setNameDraft(e.target.value)}
            className="flex-1"
          />
          {nameDirty && (
            <Button type="submit" variant="secondary" disabled={saving}>
              <Check size={14} />
              {saving ? "Saving…" : "Save name"}
            </Button>
          )}
        </form>
        {error && <p className="text-sm text-red-600 mt-2">{error}</p>}
        <p className="text-xs text-slate-400 mt-2">
          Type can&apos;t be changed after creation — Context Objects may already depend on it
          resolving to this connector&apos;s data.
        </p>
      </Card>

      {availableObjectTypes.length > 1 && (
        <Card className="mb-6">
          <SectionTitle>Object type</SectionTitle>
          <p className="text-xs text-slate-400 mb-3">
            One {typeInfo?.label ?? connector.type} connection can expose more than one kind of
            record — attributes, test, and browse below are all scoped to whichever one you pick
            here.
          </p>
          <Select
            value={selectedObjectType ?? ""}
            onChange={(e) => handleObjectTypeChange(e.target.value)}
            className="text-sm"
          >
            {availableObjectTypes.map((ot) => (
              <option key={ot.key} value={ot.key}>
                {ot.label}
              </option>
            ))}
          </Select>
        </Card>
      )}

      <Card className="mb-6">
        <div className="flex items-center justify-between mb-1">
          <SectionTitle>Attributes</SectionTitle>
          {attributesDirty && (
            <Button variant="secondary" onClick={handleSaveAttributes} disabled={savingAttributes}>
              <Check size={14} />
              {savingAttributes ? "Saving…" : "Save attributes"}
            </Button>
          )}
        </div>
        <p className="text-xs text-slate-400 mb-3">
          Which fields this connector reads from {typeInfo?.label ?? connector.type}
          {availableObjectTypes.length > 1 && selectedObjectType
            ? ` (${availableObjectTypes.find((ot) => ot.key === selectedObjectType)?.label})`
            : ""}{" "}
          — a Context Object wrapping this connector only ever sees what&apos;s selected here.
        </p>
        <div className="flex flex-col gap-1">
          {availableAttributes?.map((attr) => (
            <label
              key={attr}
              className="flex items-center gap-2.5 px-1 py-1.5 rounded-lg hover:bg-slate-50 cursor-pointer text-sm"
            >
              <input
                type="checkbox"
                checked={currentSelection.has(attr)}
                onChange={() => toggleAttribute(attr)}
                className="accent-indigo-600"
              />
              <span className="font-mono text-xs text-slate-700">{attr}</span>
            </label>
          ))}
        </div>
      </Card>

      <Card>
        <div className="flex items-center justify-between mb-1">
          <SectionTitle>Test connector</SectionTitle>
          <Button variant="secondary" onClick={handleTest} disabled={testing}>
            <PlugZap size={14} />
            {testing ? "Testing…" : "Test connector"}
          </Button>
        </div>
        <p className="text-xs text-slate-400 mb-3">
          Confirms the connection resolves to real data, filtered to the selected attributes above.
        </p>

        {testError && <p className="text-sm text-red-600">{testError}</p>}

        {testResult && (
          <div className="flex flex-col gap-2">
            <p className="text-xs font-semibold text-emerald-700">
              ✓ Connected — {testResult.sample_records.length} sample record
              {testResult.sample_records.length === 1 ? "" : "s"}
            </p>
            {testResult.sample_records.map((record, i) => (
              <div key={i} className="bg-slate-50 rounded-md p-2.5 text-xs font-mono overflow-x-auto">
                {Object.entries(record).map(([k, v]) => (
                  <div key={k} className="whitespace-nowrap">
                    <span className="text-slate-400">{k}:</span> <span className="text-slate-900">{v}</span>
                  </div>
                ))}
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card className="mt-6">
        <div className="flex items-center gap-2 mb-1">
          <Database size={14} className="text-slate-400" />
          <SectionTitle>Browse mock data</SectionTitle>
        </div>
        <p className="text-xs text-slate-400 mb-3">
          Every record and every raw field this connector&apos;s underlying{" "}
          {typeInfo?.label ?? connector.type} API would return for this object type — not just the
          selection above, and not capped to a sample.
        </p>
        {browseResult ? (
          <BrowseTable result={browseResult} />
        ) : (
          <p className="text-xs text-slate-400">Loading…</p>
        )}
      </Card>
    </div>
  );
}

export default function ConnectorDetailPage() {
  return (
    <RequireAuth>
      <ConnectorDetail />
    </RequireAuth>
  );
}
