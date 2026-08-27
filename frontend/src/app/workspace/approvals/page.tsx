"use client";

import { useState } from "react";
import Link from "next/link";
import useSWR from "swr";
import { Check, X, ArrowRight, ShieldAlert } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import { PageHeader, Card, Badge, EmptyState, Button, StatTile, StatTileRow } from "@/components/ui";
import { api, ApiError, type PendingApproval } from "@/lib/api";
import { useAuth } from "@/lib/auth";

function PendingApprovalCard({
  approval,
  onChange,
}: {
  approval: PendingApproval;
  onChange: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { user: currentUser } = useAuth();
  const canAct = currentUser?.role === approval.approver_role && !approval.is_blocked;

  async function handleDecision(decision: "approve" | "reject") {
    setError(null);
    setBusy(true);
    try {
      if (decision === "approve") {
        await api.approveInstance(approval.application_id, approval.instance_id);
      } else {
        await api.rejectInstance(approval.application_id, approval.instance_id);
      }
      onChange();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : `Failed to ${decision}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="flex items-center justify-between gap-4">
      <div className="min-w-0">
        <div className="flex items-center gap-2 mb-1">
          <Badge tone="indigo">{approval.application_name}</Badge>
          {approval.is_blocked && (
            <Badge tone="red">
              <ShieldAlert size={11} className="mr-1" strokeWidth={2.5} />
              blocked by an open Insight
            </Badge>
          )}
        </div>
        <p className="text-sm text-slate-800">
          Instance #{approval.instance_id} — {approval.state}
          <ArrowRight size={13} className="inline mx-1.5 text-slate-300" />
          {approval.to_state}
        </p>
        <p className="text-xs text-slate-400 mt-1">
          {canAct
            ? `You can act on this as ${currentUser?.role}.`
            : approval.is_blocked
              ? "Resolve the blocking Insight before this can be approved."
              : `Only ${approval.approver_role} can approve or reject this.`}
        </p>
        {error && <p className="text-xs text-red-600 mt-1">{error}</p>}
      </div>
      <div className="flex items-center gap-2 shrink-0">
        {canAct && (
          <>
            <Button onClick={() => handleDecision("approve")} disabled={busy}>
              <Check size={14} />
              Approve
            </Button>
            <Button variant="secondary" onClick={() => handleDecision("reject")} disabled={busy}>
              <X size={14} />
              Reject
            </Button>
          </>
        )}
        <Link
          href={`/workspace/instances/${approval.application_id}/${approval.instance_id}`}
          className="inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:text-indigo-700 whitespace-nowrap"
        >
          View instance
          <ArrowRight size={12} strokeWidth={2.5} />
        </Link>
      </div>
    </Card>
  );
}

function ApprovalsWorkspace() {
  const { data: approvals, mutate } = useSWR<PendingApproval[]>(
    "/approvals/pending",
    () => api.listPendingApprovals()
  );
  const { user: currentUser } = useAuth();
  const mine = approvals?.filter((a) => a.approver_role === currentUser?.role) ?? [];
  const others = approvals?.filter((a) => a.approver_role !== currentUser?.role) ?? [];

  return (
    <div className="max-w-3xl">
      <PageHeader
        title="Approvals"
        description="Every instance currently awaiting approval, across every Application — you don't need to already be on the right page to find it."
      />

      <StatTileRow>
        <StatTile label="Pending" value={String(approvals?.length ?? "—")} />
        <StatTile label="Waiting on you" value={String(mine.length)} />
        <StatTile
          label="Blocked"
          value={String(approvals?.filter((a) => a.is_blocked).length ?? 0)}
        />
      </StatTileRow>

      {approvals === undefined ? null : approvals.length === 0 ? (
        <EmptyState>Nothing is currently awaiting approval.</EmptyState>
      ) : (
        <div className="flex flex-col gap-6">
          {mine.length > 0 && (
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-400 mb-2">
                Waiting on you
              </p>
              <div className="flex flex-col gap-3">
                {mine.map((a) => (
                  <PendingApprovalCard key={`${a.application_id}-${a.instance_id}`} approval={a} onChange={mutate} />
                ))}
              </div>
            </div>
          )}
          {others.length > 0 && (
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-400 mb-2">
                Waiting on someone else
              </p>
              <div className="flex flex-col gap-3">
                {others.map((a) => (
                  <PendingApprovalCard key={`${a.application_id}-${a.instance_id}`} approval={a} onChange={mutate} />
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function ApprovalsPage() {
  return (
    <RequireAuth>
      <ApprovalsWorkspace />
    </RequireAuth>
  );
}
