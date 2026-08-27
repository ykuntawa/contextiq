"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import useSWR from "swr";
import { Plus, Plug, ChevronRight } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import { PageHeader, Card, SectionTitle, EmptyState, Button, Input, Select } from "@/components/ui";
import { api, fetcher, ApiError, type ConnectorRecord, type ConnectorType } from "@/lib/api";

function ConnectorsAdmin() {
  const { data: connectors, mutate } = useSWR<ConnectorRecord[]>("/connectors", fetcher);
  const { data: types } = useSWR<ConnectorType[]>("/connectors/types", fetcher);

  const [name, setName] = useState("");
  const [type, setType] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await api.createConnector({ name, type });
      setName("");
      setType("");
      mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add connector");
    } finally {
      setSubmitting(false);
    }
  }

  const labelForType = (t: string) => types?.find((entry) => entry.type === t)?.label ?? t;

  return (
    <div className="max-w-2xl">
      <PageHeader
        title="Connectors"
        description="Connected external systems (EP1) that supply data to Context Objects — e.g. ServiceNow, Salesforce, Workday. Simulated via fixture data for this POC, not a live API/OAuth integration."
      />

      <Card className="mb-6">
        <SectionTitle>Connectors ({connectors?.length ?? 0})</SectionTitle>
        <div className="flex flex-col gap-1">
          {connectors?.map((connector) => (
            <Link
              key={connector.id}
              href={`/admin/connectors/${connector.id}`}
              className="flex items-center justify-between gap-3 px-3 py-2.5 rounded-lg hover:bg-slate-50 group"
            >
              <div className="flex items-center gap-3">
                <div className="w-8 h-8 rounded-lg bg-indigo-50 flex items-center justify-center shrink-0">
                  <Plug size={14} className="text-indigo-600" />
                </div>
                <div>
                  <p className="text-sm font-medium text-slate-900">{connector.name}</p>
                  <p className="text-xs text-slate-400">{labelForType(connector.type)}</p>
                </div>
              </div>
              <ChevronRight
                size={16}
                className="text-slate-300 group-hover:text-slate-400 transition-colors"
              />
            </Link>
          ))}
          {connectors?.length === 0 && <EmptyState>No connectors yet — add one below.</EmptyState>}
        </div>
      </Card>

      <Card>
        <SectionTitle>Connect a source</SectionTitle>
        <form onSubmit={handleSubmit} className="flex flex-col gap-3">
          <div className="flex gap-2">
            <Input
              placeholder="Name (e.g. ServiceNow - IT Ops)"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="flex-1"
              required
            />
            <Select value={type} onChange={(e) => setType(e.target.value)} className="flex-1" required>
              <option value="">Type…</option>
              {types?.map((entry) => (
                <option key={entry.type} value={entry.type}>
                  {entry.label}
                </option>
              ))}
            </Select>
            <Button type="submit" disabled={submitting}>
              <Plus size={14} strokeWidth={2.5} />
              Add connector
            </Button>
          </div>
          {error && <p className="text-sm text-red-600">{error}</p>}
        </form>
      </Card>
    </div>
  );
}

export default function ConnectorsPage() {
  return (
    <RequireAuth>
      <ConnectorsAdmin />
    </RequireAuth>
  );
}
