"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import useSWR from "swr";
import { Plus, Share2, ChevronRight } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import { PageHeader, Card, Badge, EmptyState, Button, Input, Select } from "@/components/ui";
import {
  api,
  fetcher,
  ApiError,
  type ContextObjectRecord,
  type Application,
  type ConnectorRecord,
  type ConnectorType,
  type FieldDefinition,
} from "@/lib/api";

function ContextObjectsList() {
  const { data: contextObjects, error, isLoading, mutate } = useSWR<ContextObjectRecord[]>(
    "/context-objects",
    fetcher
  );
  const { data: applications } = useSWR<Application[]>("/applications", fetcher);
  const { data: connectors } = useSWR<ConnectorRecord[]>("/connectors", fetcher);
  const { data: connectorTypes } = useSWR<ConnectorType[]>("/connectors/types", fetcher);

  const [name, setName] = useState("");
  const [identityKey, setIdentityKey] = useState("");
  const [sourceType, setSourceType] = useState<"application" | "connector">("application");
  const [sourceId, setSourceId] = useState("");
  const [sourceObjectTypeOverride, setSourceObjectTypeOverride] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);

  // One Connector/credential can expose more than one object type (e.g.
  // Salesforce Cases *and* Deals) — which one this Context Object reads
  // is a separate choice from which Connector it wraps, defaulting to the
  // first available once a connector's picked.
  const selectedConnector = connectors?.find((c) => String(c.id) === sourceId);
  const connectorTypeInfo = connectorTypes?.find((t) => t.type === selectedConnector?.type);
  const availableObjectTypes = connectorTypeInfo?.object_types ?? [];
  const sourceObjectType = sourceObjectTypeOverride ?? availableObjectTypes[0]?.key ?? "";

  // The real field/attribute vocabulary of whatever source is picked — the
  // only valid identity_key choices, since the backend now rejects
  // anything else. Keyed off sourceId (and, for connectors, object type)
  // so switching sources always refetches.
  const { data: applicationFields } = useSWR<FieldDefinition[]>(
    sourceType === "application" && sourceId ? `/applications/${sourceId}/fields` : null,
    fetcher
  );
  const { data: connectorAttributes } = useSWR<string[]>(
    sourceType === "connector" && sourceId && sourceObjectType
      ? `/connectors/${sourceId}/attributes?object_type=${sourceObjectType}`
      : null,
    fetcher
  );
  const identityKeyOptions =
    sourceType === "application"
      ? applicationFields?.map((f) => f.field_name) ?? []
      : connectorAttributes ?? [];

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    setSubmitting(true);
    try {
      await api.createContextObject({
        name,
        identity_key: identityKey,
        source_type: sourceType,
        source_id: Number(sourceId),
        source_object_type: sourceType === "connector" ? sourceObjectType : undefined,
      });
      setName("");
      setIdentityKey("");
      setSourceId("");
      setSourceObjectTypeOverride(null);
      setShowForm(false);
      mutate();
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "Failed to create Context Object");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div>
      <div className="flex items-start justify-between">
        <PageHeader
          title="Context Objects"
          description="Reasoning objects — an identity key, relationships to other objects — shared by EP1 (connectors) and EP2 (Applications) in one graph."
        />
        <Button onClick={() => setShowForm((v) => !v)}>
          <Plus size={15} strokeWidth={2.5} />
          New Context Object
        </Button>
      </div>

      {showForm && (
        <Card className="mb-6">
          <form onSubmit={handleCreate} className="flex flex-col gap-3">
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => {
                  setSourceType("application");
                  setSourceId("");
                  setIdentityKey("");
                }}
                className={`text-xs px-3 py-1.5 rounded-lg border ${
                  sourceType === "application"
                    ? "bg-indigo-50 border-indigo-200 text-indigo-700 font-medium"
                    : "border-slate-200 text-slate-500"
                }`}
              >
                Wraps an Application (EP2)
              </button>
              <button
                type="button"
                onClick={() => {
                  setSourceType("connector");
                  setSourceId("");
                  setIdentityKey("");
                }}
                className={`text-xs px-3 py-1.5 rounded-lg border ${
                  sourceType === "connector"
                    ? "bg-indigo-50 border-indigo-200 text-indigo-700 font-medium"
                    : "border-slate-200 text-slate-500"
                }`}
              >
                Wraps a Connector (EP1)
              </button>
            </div>

            <div className="flex gap-3">
              <Input
                placeholder="Name (e.g. Vendor_Contract)"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="flex-1"
                autoFocus
                required
              />
              {sourceType === "application" ? (
                <Select
                  value={sourceId}
                  onChange={(e) => {
                    setSourceId(e.target.value);
                    setIdentityKey("");
                  }}
                  className="flex-1"
                  required
                >
                  <option value="">Wraps Application…</option>
                  {applications?.map((app) => (
                    <option key={app.id} value={app.id}>
                      {app.name}
                    </option>
                  ))}
                </Select>
              ) : (
                <Select
                  value={sourceId}
                  onChange={(e) => {
                    setSourceId(e.target.value);
                    setSourceObjectTypeOverride(null);
                    setIdentityKey("");
                  }}
                  className="flex-1"
                  required
                >
                  <option value="">Wraps Connector…</option>
                  {connectors?.map((connector) => (
                    <option key={connector.id} value={connector.id}>
                      {connector.name}
                    </option>
                  ))}
                </Select>
              )}
              {sourceType === "connector" && sourceId && availableObjectTypes.length > 1 && (
                <Select
                  value={sourceObjectType}
                  onChange={(e) => {
                    setSourceObjectTypeOverride(e.target.value);
                    setIdentityKey("");
                  }}
                  className="flex-1"
                  required
                >
                  {availableObjectTypes.map((ot) => (
                    <option key={ot.key} value={ot.key}>
                      {ot.label}
                    </option>
                  ))}
                </Select>
              )}
              <Select
                value={identityKey}
                onChange={(e) => setIdentityKey(e.target.value)}
                className="flex-1"
                disabled={!sourceId}
                required
              >
                <option value="">Identity key…</option>
                {identityKeyOptions.map((field) => (
                  <option key={field} value={field}>
                    {field}
                  </option>
                ))}
              </Select>
              <Button type="submit" disabled={submitting}>
                {submitting ? "Creating…" : "Create"}
              </Button>
            </div>
            {sourceType === "connector" && connectors?.length === 0 && (
              <p className="text-xs text-amber-600">
                No connectors yet — add one in Admin → Connectors first.
              </p>
            )}
            {sourceType === "connector" && sourceId && connectorAttributes?.length === 0 && (
              <p className="text-xs text-amber-600">
                This connector has no attributes selected yet — pick some on its detail page first.
              </p>
            )}
            {formError && <p className="text-sm text-red-600">{formError}</p>}
          </form>
        </Card>
      )}

      {isLoading && <p className="text-sm text-slate-400">Loading…</p>}
      {error && <p className="text-sm text-red-600">{error.message}</p>}

      <div className="flex flex-col gap-2.5">
        {contextObjects?.map((obj) => (
          <Link key={obj.id} href={`/admin/context-objects/${obj.id}`}>
            <Card className="flex items-center justify-between hover:border-indigo-300 hover:shadow-md transition-all group">
              <div className="flex items-center gap-3">
                <div className="w-9 h-9 rounded-lg bg-indigo-50 flex items-center justify-center shrink-0">
                  <Share2 size={16} className="text-indigo-600" strokeWidth={2} />
                </div>
                <div>
                  <p className="font-medium text-sm text-slate-900">{obj.name}</p>
                  <p className="text-xs text-slate-500">
                    identity key: {obj.identity_key} — {obj.source_type}
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-3">
                <Badge tone={obj.status === "live" ? "emerald" : "neutral"}>{obj.status}</Badge>
                <ChevronRight
                  size={16}
                  className="text-slate-300 group-hover:text-slate-400 transition-colors"
                />
              </div>
            </Card>
          </Link>
        ))}
        {contextObjects?.length === 0 && (
          <EmptyState>No Context Objects yet — create one above.</EmptyState>
        )}
      </div>
    </div>
  );
}

export default function ContextObjectsPage() {
  return (
    <RequireAuth>
      <ContextObjectsList />
    </RequireAuth>
  );
}
