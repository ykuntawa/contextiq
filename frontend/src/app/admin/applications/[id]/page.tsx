"use client";

import { use, useState } from "react";
import Link from "next/link";
import useSWR from "swr";
import { ChevronLeft, ArrowUpRight, Rocket, Plus } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import { FieldsPanel } from "@/components/FieldsPanel";
import { TestExtractionPanel } from "@/components/TestExtractionPanel";
import { StatesPanel } from "@/components/StatesPanel";
import { TransitionsPanel } from "@/components/TransitionsPanel";
import { CreationTriggersPanel } from "@/components/CreationTriggersPanel";
import { UsagePanel } from "@/components/UsagePanel";
import { Badge, Button } from "@/components/ui";
import { api, fetcher, ApiError, type Application } from "@/lib/api";

function ApplicationDetail({ applicationId }: { applicationId: number }) {
  const { data: applications, mutate } = useSWR<Application[]>("/applications", fetcher);
  const application = applications?.find((a) => a.id === applicationId);

  const [publishing, setPublishing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handlePublish() {
    setError(null);
    setPublishing(true);
    try {
      await api.publishApplication(applicationId);
      mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to publish");
    } finally {
      setPublishing(false);
    }
  }

  const isLive = application?.status === "live";

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Link
          href="/admin/applications"
          className="inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-900 mb-3"
        >
          <ChevronLeft size={14} strokeWidth={2.5} />
          Applications
        </Link>
        <div className="flex items-center justify-between">
          <div>
            <div className="flex items-center gap-3">
              <h1 className="text-2xl font-semibold text-slate-900 tracking-tight">
                {application?.name ?? `Application #${applicationId}`}
              </h1>
              {application && (
                <Badge tone={isLive ? "emerald" : "neutral"}>{application.status}</Badge>
              )}
            </div>
            {application && (
              <p className="text-sm text-slate-500 mt-1">
                doc type: {application.doc_type_name ?? "not set"}
              </p>
            )}
            <Link
              href={`/workspace/instances?application_id=${applicationId}`}
              className="inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:text-indigo-800 mt-2"
            >
              View instances in Workspace
              <ArrowUpRight size={13} strokeWidth={2.5} />
            </Link>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {isLive ? (
              <Link href={`/workspace/instances/new/${applicationId}`}>
                <Button>
                  <Plus size={14} strokeWidth={2.5} />
                  Create instance
                </Button>
              </Link>
            ) : (
              <Button onClick={handlePublish} disabled={publishing}>
                <Rocket size={14} strokeWidth={2.5} />
                {publishing ? "Publishing…" : "Publish"}
              </Button>
            )}
          </div>
        </div>
        {error && <p className="text-sm text-red-600 mt-2">{error}</p>}
        {!isLive && (
          <p className="text-xs text-slate-400 mt-1">
            Publish to create real instances — needs at least one field, one state, and an initial state.
          </p>
        )}
      </div>

      <FieldsPanel applicationId={applicationId} />
      <TestExtractionPanel applicationId={applicationId} />
      <StatesPanel applicationId={applicationId} />
      <TransitionsPanel applicationId={applicationId} />
      <CreationTriggersPanel applicationId={applicationId} />
      <UsagePanel applicationId={applicationId} />
    </div>
  );
}

export default function ApplicationDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);

  return (
    <RequireAuth>
      <ApplicationDetail applicationId={Number(id)} />
    </RequireAuth>
  );
}
