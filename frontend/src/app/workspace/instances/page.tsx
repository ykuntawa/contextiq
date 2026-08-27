"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import useSWR from "swr";
import { Plus, FlaskConical, ChevronRight } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import { getTypeVisual } from "@/lib/typeVisuals";
import {
  PageHeader,
  Card,
  Badge,
  EmptyState,
  Button,
  Select,
  StatTile,
  StatTileRow,
} from "@/components/ui";
import {
  api,
  fetcher,
  ApiError,
  type Application,
  type InstanceWithApplication,
} from "@/lib/api";

function InstanceRowMeta({ applicationId, instanceId }: { applicationId: number; instanceId: number }) {
  const { data: fields } = useSWR(
    `/applications/${applicationId}/instances/${instanceId}/fields`,
    fetcher
  );
  const { data: usage } = useSWR(
    ["instance-usage", applicationId, instanceId],
    () => api.getInstanceUsage(applicationId, instanceId)
  );

  const fieldCount = Array.isArray(fields) ? fields.length : null;

  return (
    <>
      <span className="text-xs text-slate-400 w-24 text-right">
        {fieldCount !== null ? `${fieldCount} fields` : "…"}
      </span>
      <span className="text-xs text-slate-400 w-20 text-right">
        {usage && usage.call_count > 0 ? `$${usage.total_estimated_cost_usd.toFixed(4)}` : "—"}
      </span>
    </>
  );
}

function InstancesList() {
  const searchParams = useSearchParams();
  const initialFilter = searchParams.get("application_id");

  const [applicationFilter, setApplicationFilter] = useState<string>(initialFilter ?? "");
  const [showForm, setShowForm] = useState(false);
  const [newInstanceAppId, setNewInstanceAppId] = useState<string>(initialFilter ?? "");
  const [isTest, setIsTest] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const { data: applications } = useSWR<Application[]>("/applications", fetcher);

  const filterId = applicationFilter ? Number(applicationFilter) : undefined;
  const { data: instances, mutate } = useSWR<InstanceWithApplication[]>(
    ["all-instances", filterId],
    () => api.listAllInstances(filterId)
  );

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!newInstanceAppId) {
      setError("Choose an Application first.");
      return;
    }
    setSubmitting(true);
    try {
      await api.createInstance(Number(newInstanceAppId), isTest);
      setIsTest(false);
      setShowForm(false);
      mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create instance");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div>
      <div className="flex items-start justify-between">
        <PageHeader
          title="Instances"
          description="Real records — vendor contracts, purchase orders, and more — across every Application."
        />
        <Button onClick={() => setShowForm((v) => !v)}>
          <Plus size={15} strokeWidth={2.5} />
          New instance
        </Button>
      </div>

      <StatTileRow>
        <StatTile label="Total instances" value={String(instances?.length ?? "—")} />
        <StatTile
          label="Real (non-test)"
          value={instances ? String(instances.filter((i) => !i.is_test).length) : "—"}
        />
        <StatTile label="Applications" value={String(applications?.length ?? "—")} />
      </StatTileRow>

      {showForm && (
        <Card className="mb-6">
          <form onSubmit={handleCreate} className="flex flex-col gap-3">
            <div className="flex gap-3 items-center">
              <Select
                value={newInstanceAppId}
                onChange={(e) => setNewInstanceAppId(e.target.value)}
                className="flex-1"
                required
              >
                <option value="">Select an Application…</option>
                {applications?.map((app) => (
                  <option key={app.id} value={app.id}>
                    {app.name}
                  </option>
                ))}
              </Select>
              <label className="flex items-center gap-1.5 text-xs text-slate-600 whitespace-nowrap cursor-pointer">
                <input type="checkbox" checked={isTest} onChange={(e) => setIsTest(e.target.checked)} />
                <FlaskConical size={13} />
                Test instance
              </label>
              <Button type="submit" disabled={submitting}>
                {submitting ? "Creating…" : "Create"}
              </Button>
            </div>
            {error && <p className="text-sm text-red-600">{error}</p>}
          </form>
        </Card>
      )}

      <div className="flex items-center gap-2 mb-4">
        <span className="text-xs text-slate-500">Filter:</span>
        <Select
          value={applicationFilter}
          onChange={(e) => setApplicationFilter(e.target.value)}
          className="w-56"
        >
          <option value="">All Applications</option>
          {applications?.map((app) => (
            <option key={app.id} value={app.id}>
              {app.name}
            </option>
          ))}
        </Select>
      </div>

      <div className="flex flex-col gap-1.5">
        {instances?.map((instance) => {
          const visual = getTypeVisual(instance.application_name);
          return (
          <Link
            key={instance.id}
            href={`/workspace/instances/${instance.application_id}/${instance.id}`}
          >
            <Card className="flex items-center justify-between hover:border-indigo-300 hover:shadow-md transition-all group py-3.5">
              <div className="flex items-center gap-3">
                <div className={`w-9 h-9 rounded-lg ${visual.bg} flex items-center justify-center shrink-0`}>
                  <visual.Icon size={16} className={visual.fg} strokeWidth={2} />
                </div>
                <div>
                  <p className="font-medium text-sm text-slate-900 flex items-center gap-2">
                    {instance.application_name}
                    <span className="text-slate-400 font-normal">#{instance.id}</span>
                    {instance.is_test && <Badge tone="amber">test</Badge>}
                  </p>
                  <p className="text-xs text-slate-400">
                    updated {new Date(instance.updated_at).toLocaleString()}
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-4">
                <InstanceRowMeta applicationId={instance.application_id} instanceId={instance.id} />
                <Badge tone="neutral">{instance.state}</Badge>
                <ChevronRight
                  size={16}
                  className="text-slate-300 group-hover:text-slate-400 transition-colors"
                />
              </div>
            </Card>
          </Link>
          );
        })}
        {instances?.length === 0 && (
          <EmptyState>No instances yet — create one above.</EmptyState>
        )}
      </div>
    </div>
  );
}

export default function WorkspaceInstancesPage() {
  return (
    <RequireAuth>
      <InstancesList />
    </RequireAuth>
  );
}
