"use client";

import { useRef, useState, type ChangeEvent } from "react";
import Link from "next/link";
import useSWR from "swr";
import {
  ChevronLeft,
  Upload,
  RefreshCw,
  FileText,
  CheckCircle2,
  XCircle,
  Ban,
  ShieldCheck,
  RotateCcw,
  CircleSlash,
  Check,
  MessageSquareWarning,
  Users,
  Megaphone,
} from "lucide-react";
import {
  api,
  fetcher,
  ApiError,
  type ApplicationInstance,
  type ApplicationDocument,
  type ExtractedFieldRecord,
  type StateDefinition,
  type TransitionRule,
  type Approval,
  type InsightRecord,
  type NotificationRecord,
} from "@/lib/api";
import { Card, SectionTitle, Badge, EmptyState, Button, Select, StatTile, ConfidenceBar } from "@/components/ui";
import { StateStepper } from "@/components/StateStepper";
import { DocumentPreviewModal } from "@/components/DocumentPreviewModal";
import { LLMUsageStats } from "@/components/UsagePanel";
import { AskPanel } from "@/components/AskPanel";
import { useAuth } from "@/lib/auth";

// Tailwind's build-time scanner only picks up literal class name strings —
// see frontend/src/app/workspace/insights/page.tsx for the same lookup-table
// workaround (a template-literal class here would silently produce no CSS).
const SEVERITY_BAR_CLASS = {
  high: "bg-red-500",
  medium: "bg-amber-500",
  low: "bg-emerald-500",
} as const;

function BlockingInsightCard({
  insight,
  onChange,
}: {
  insight: InsightRecord;
  onChange: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const { data: notifications, mutate: mutateNotifications } = useSWR<NotificationRecord[]>(
    ["insight-notifications", insight.id],
    () => api.getInsightNotifications(insight.id)
  );
  const { user: currentUser } = useAuth();
  const isAdmin = currentUser?.role === "Admin";
  // Every Insight rendered here is already high-severity + open (that's
  // what makes it blocking — see get_blocking_insights), so this is
  // gated whenever any review_role_label was configured at all.
  const isGated = insight.authorized_roles.length > 0;
  const canAct = !isGated || insight.authorized_roles.includes(currentUser?.role ?? "");

  async function handleResolve(status: "resolved" | "disputed") {
    setBusy(true);
    try {
      await api.resolveInsight(insight.id, status);
      onChange();
    } finally {
      setBusy(false);
    }
  }

  async function handleEscalate() {
    setBusy(true);
    try {
      await api.escalateInsight(insight.id);
      mutateNotifications();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex gap-3 rounded-lg border border-red-100 bg-red-50/50 p-3">
      <div className={`w-1 rounded-full shrink-0 ${SEVERITY_BAR_CLASS[insight.severity]}`} />
      <div className="flex-1 min-w-0">
        <p className="text-sm text-slate-900">{insight.claim}</p>
        <div className="mt-1.5 flex flex-col gap-0.5">
          {insight.citations.map((citation, i) => (
            <p key={i} className="text-xs font-mono text-slate-500">
              {citation.source}.{citation.field} → {citation.value}
            </p>
          ))}
        </div>
        {notifications && notifications.length > 0 && (
          <div className="mt-2 flex items-center gap-1.5 text-xs text-slate-500">
            <Users size={12} />
            Routed to{" "}
            {notifications
              .map((n) => `${n.role_label} (${n.recipient_name ?? n.recipient_email ?? n.raw_value})`)
              .join(", ")}
          </div>
        )}
        {!canAct && (
          <p className="text-xs text-slate-400 mt-2">
            Only {insight.authorized_roles.join(" or ")} can resolve or dispute this.
          </p>
        )}
        <div className="mt-2.5 flex items-center gap-2">
          {canAct && (
            <>
              <Button variant="secondary" onClick={() => handleResolve("resolved")} disabled={busy}>
                <Check size={13} strokeWidth={2.5} />
                Resolve
              </Button>
              <Button variant="ghost" onClick={() => handleResolve("disputed")} disabled={busy}>
                <MessageSquareWarning size={13} strokeWidth={2.5} />
                Dispute
              </Button>
            </>
          )}
          {!canAct && isAdmin && (
            <Button variant="ghost" onClick={handleEscalate} disabled={busy}>
              <Megaphone size={13} strokeWidth={2.5} />
              Escalate
            </Button>
          )}
          <Link
            href="/workspace/insights"
            className="text-xs text-slate-400 hover:text-slate-600 ml-auto"
          >
            View all Insights →
          </Link>
        </div>
      </div>
    </div>
  );
}

export function InstanceDetail({
  applicationId,
  instanceId,
}: {
  applicationId: number;
  instanceId: number;
}) {
  const { data: instances, mutate: mutateInstances } = useSWR<ApplicationInstance[]>(
    `/applications/${applicationId}/instances`,
    fetcher
  );
  const instance = instances?.find((i) => i.id === instanceId);

  const { data: documents, mutate: mutateDocuments } = useSWR<ApplicationDocument[]>(
    `/applications/${applicationId}/instances/${instanceId}/documents`,
    fetcher
  );
  const [previewDoc, setPreviewDoc] = useState<ApplicationDocument | null>(null);
  const {
    data: extractedFields,
    mutate: mutateFields,
  } = useSWR<ExtractedFieldRecord[]>(
    `/applications/${applicationId}/instances/${instanceId}/fields`,
    fetcher
  );
  const { data: usage, mutate: mutateUsage } = useSWR(
    ["instance-usage", applicationId, instanceId],
    () => api.getInstanceUsage(applicationId, instanceId)
  );
  const { data: states } = useSWR<StateDefinition[]>(
    `/applications/${applicationId}/states`,
    fetcher
  );
  const { data: transitions } = useSWR<TransitionRule[]>(
    `/applications/${applicationId}/transitions`,
    fetcher
  );
  const { data: approvals, mutate: mutateApprovals } = useSWR<Approval[]>(
    ["instance-approvals", applicationId, instanceId],
    () => api.listInstanceApprovals(applicationId, instanceId)
  );
  const { data: pendingTransition, mutate: mutatePendingTransition } = useSWR(
    ["pending-transition", applicationId, instanceId],
    () => api.getPendingTransition(applicationId, instanceId)
  );
  const { data: blockingInsights, mutate: mutateBlockingInsights } = useSWR<InsightRecord[]>(
    ["blocking-insights", applicationId, instanceId],
    () => api.getBlockingInsights(applicationId, instanceId)
  );
  const isBlocked = (blockingInsights?.length ?? 0) > 0;

  const { user: currentUser } = useAuth();
  const isAdmin = currentUser?.role === "Admin";

  const currentStateDef = states?.find((s) => s.name === instance?.state);
  const latestApproval = approvals && approvals.length > 0 ? approvals[approvals.length - 1] : null;
  const outcome = currentStateDef?.is_terminal && latestApproval ? latestApproval.decision : null;
  // Approval-gated pending transitions hide manual override — otherwise
  // someone could bypass the approval step by just picking the state by
  // hand. Everything else (no pending transition at all, or an automatic
  // one) falls through to free manual control.
  const awaitingApproval = pendingTransition?.requires_approval ?? false;
  // Approve/Reject are only shown to the specific role the pending
  // transition names — not to every user who happens to see it pending,
  // and not to Admin by default either (no blanket override; Admin gets
  // Cancel instead, a separate action below).
  const canActOnPending = awaitingApproval && currentUser?.role === pendingTransition?.approver_role && !isBlocked;
  // Once any TransitionRule exists for this Application, manual state
  // changes are constrained to follow that graph — no jumping to arbitrary
  // states. Only an Application with zero transitions defined at all stays
  // free-form (the "JIRA use case": no graph to enforce, so nothing to
  // constrain against).
  const hasAnyTransitions = (transitions?.length ?? 0) > 0;
  const canAdvance = !awaitingApproval && pendingTransition != null && !isBlocked;
  const stuckUnderGraph = !awaitingApproval && hasAnyTransitions && pendingTransition == null;

  const avgConfidence =
    extractedFields && extractedFields.length > 0
      ? extractedFields.reduce((sum, f) => sum + f.confidence, 0) / extractedFields.length
      : null;

  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [manualState, setManualState] = useState("");
  // Terminal states lock the manual dropdown (JIRA-style) until explicitly
  // reopened — prevents accidentally dragging a Done/Completed instance
  // around. Reset whenever a manual state change actually goes through.
  const [reopened, setReopened] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  function clearMessages() {
    setActionMessage(null);
    setActionError(null);
  }

  async function handleUpload(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    clearMessages();
    setUploading(true);
    try {
      await api.uploadDocument(applicationId, instanceId, file);
      setActionMessage("Uploaded — extraction runs in the background, refresh fields shortly.");
      mutateDocuments();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Upload failed");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function handleRunExtraction() {
    clearMessages();
    try {
      await api.runExtraction(applicationId, instanceId);
      setActionMessage("Extraction re-run.");
      mutateFields();
      mutateUsage();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Extraction failed");
    }
  }

  async function handleManualState() {
    clearMessages();
    try {
      await api.setInstanceState(applicationId, instanceId, manualState);
      setActionMessage(`State manually set to ${manualState}.`);
      setManualState("");
      setReopened(false);
      mutateInstances();
      mutatePendingTransition();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Failed to set state");
    }
  }

  async function handleAdvance() {
    clearMessages();
    try {
      const updated = await api.advanceInstance(applicationId, instanceId);
      setActionMessage(`Advanced to ${updated.state}.`);
      mutateInstances();
      mutatePendingTransition();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Advance failed");
    }
  }

  async function handleApprove() {
    clearMessages();
    try {
      await api.approveInstance(applicationId, instanceId);
      setActionMessage("Approved — state advanced.");
      mutateInstances();
      mutateApprovals();
      mutatePendingTransition();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Approve failed");
    }
  }

  async function handleReject() {
    clearMessages();
    try {
      await api.rejectInstance(applicationId, instanceId);
      setActionMessage("Rejected — state moved to the rejection state.");
      mutateInstances();
      mutateApprovals();
      mutatePendingTransition();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Reject failed");
    }
  }

  async function handleCancel() {
    clearMessages();
    try {
      await api.cancelInstance(applicationId, instanceId);
      setActionMessage("Cancelled by Admin.");
      mutateInstances();
      mutatePendingTransition();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Cancel failed");
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Link
          href="/workspace/instances"
          className="inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-900 mb-3"
        >
          <ChevronLeft size={14} strokeWidth={2.5} />
          Instances
        </Link>
        <div className="flex items-center gap-3">
          <h1 className="text-2xl font-semibold text-slate-900 tracking-tight">
            Instance #{instanceId}
          </h1>
          {instance?.is_test && <Badge tone="amber">test</Badge>}
          {outcome && (
            <Badge tone={outcome === "approved" ? "emerald" : "red"}>
              Outcome: {outcome}
            </Badge>
          )}
        </div>
      </div>

      {(actionMessage || actionError) && (
        <div
          className={`flex items-center gap-2 text-sm rounded-lg px-3.5 py-2.5 ${
            actionError ? "bg-red-50 text-red-700" : "bg-emerald-50 text-emerald-700"
          }`}
        >
          {actionError ? <XCircle size={15} /> : <CheckCircle2 size={15} />}
          {actionError ?? actionMessage}
        </div>
      )}

      {isBlocked && (
        <Card>
          <SectionTitle>
            Blocked — {blockingInsights?.length} open high-severity{" "}
            {blockingInsights?.length === 1 ? "Insight" : "Insights"}
          </SectionTitle>
          <div className="flex flex-col gap-2">
            {blockingInsights?.map((insight) => (
              <BlockingInsightCard
                key={insight.id}
                insight={insight}
                onChange={() => {
                  mutateBlockingInsights();
                  mutatePendingTransition();
                }}
              />
            ))}
          </div>
        </Card>
      )}

      <Card>
        <SectionTitle>Actions</SectionTitle>
        <div className="flex flex-col gap-2">
          {awaitingApproval && (
            <div className="flex items-center gap-1.5 text-xs text-amber-700">
              <ShieldCheck size={12} strokeWidth={2.5} />
              Waiting on {pendingTransition?.approver_role} to move to {pendingTransition?.to_state}
              {!canActOnPending && !isBlocked && " — you don't have permission to act on this"}
            </div>
          )}
          {isBlocked && pendingTransition != null && (
            <div className="flex items-center gap-1.5 text-xs text-red-700">
              <ShieldCheck size={12} strokeWidth={2.5} />
              Resolve or dispute the Insight above before this can advance
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2">
            {canActOnPending && (
              <>
                <Button onClick={handleApprove} className="!bg-emerald-600 hover:!bg-emerald-700">
                  Approve
                </Button>
                <Button onClick={handleReject} className="!bg-red-600 hover:!bg-red-700">
                  <Ban size={13} strokeWidth={2.5} />
                  Reject
                </Button>
              </>
            )}
            {!awaitingApproval && currentStateDef?.is_terminal && !reopened && (
              <Button variant="secondary" onClick={() => setReopened(true)}>
                <RotateCcw size={13} strokeWidth={2.5} />
                Reopen
              </Button>
            )}
            {(!currentStateDef?.is_terminal || reopened) && canAdvance && (
              <Button onClick={handleAdvance}>Advance to {pendingTransition?.to_state}</Button>
            )}
            {(!currentStateDef?.is_terminal || reopened) && stuckUnderGraph && (
              <p className="text-xs text-slate-400">
                No transition defined from {instance?.state} — an Admin needs to add one.
              </p>
            )}
            {(!currentStateDef?.is_terminal || reopened) && !awaitingApproval && !hasAnyTransitions && (
              <>
                <Select
                  value={manualState}
                  onChange={(e) => setManualState(e.target.value)}
                  className="text-xs"
                >
                  <option value="">change state…</option>
                  {states?.map((s) => (
                    <option key={s.id} value={s.name}>
                      {s.name}
                    </option>
                  ))}
                </Select>
                <Button variant="secondary" onClick={handleManualState} disabled={!manualState}>
                  Set
                </Button>
              </>
            )}
            {isAdmin && (
              <Button
                variant="secondary"
                onClick={handleCancel}
                className="!text-red-600 !border-red-200 hover:!bg-red-50 ml-auto"
              >
                <CircleSlash size={13} strokeWidth={2.5} />
                Cancel
              </Button>
            )}
          </div>
        </div>
      </Card>

      <Card>
        <div className="grid grid-cols-4 gap-4 mb-6">
          <StatTile label="state" value={instance?.state ?? "—"} />
          <StatTile label="fields extracted" value={String(extractedFields?.length ?? 0)} />
          <StatTile
            label="avg. confidence"
            value={avgConfidence !== null ? `${Math.round(avgConfidence * 100)}%` : "—"}
          />
          <StatTile
            label="LLM cost"
            value={usage && usage.call_count > 0 ? `$${usage.total_estimated_cost_usd.toFixed(4)}` : "—"}
          />
        </div>
        {states && states.length > 0 && instance && (
          <StateStepper
            states={states}
            transitions={transitions ?? []}
            approvals={approvals ?? []}
            currentState={instance.state}
          />
        )}
      </Card>

      {usage && <LLMUsageStats usage={usage} />}

      <Card>
        <div className="flex items-center justify-between mb-3">
          <SectionTitle>Documents ({documents?.length ?? 0})</SectionTitle>
          <div className="flex items-center gap-2">
            <Button variant="secondary" onClick={handleRunExtraction}>
              <RefreshCw size={13} strokeWidth={2.5} />
              Re-run extraction
            </Button>
            <label className="inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium bg-indigo-600 text-white hover:bg-indigo-700 cursor-pointer transition-colors">
              <Upload size={14} strokeWidth={2.5} />
              {uploading ? "Uploading…" : "Upload document"}
              <input
                ref={fileInputRef}
                type="file"
                className="hidden"
                onChange={handleUpload}
                disabled={uploading}
              />
            </label>
          </div>
        </div>
        <div className="flex flex-col gap-1">
          {documents?.map((doc) => (
            <button
              key={doc.id}
              onClick={() => setPreviewDoc(doc)}
              className="flex items-center gap-2.5 px-3 py-2 rounded-lg hover:bg-slate-50 text-left cursor-pointer transition-colors w-full"
            >
              <FileText size={14} className="text-slate-400 shrink-0" />
              <span className="text-sm text-slate-800 hover:text-indigo-600">{doc.filename}</span>
              <span className="text-xs text-slate-400 ml-auto">
                {new Date(doc.uploaded_at).toLocaleString()}
              </span>
            </button>
          ))}
          {documents?.length === 0 && <EmptyState>No documents uploaded yet.</EmptyState>}
        </div>
      </Card>

      {documents && documents.length > 0 && <AskPanel applicationInstanceId={instanceId} />}

      {previewDoc && (
        <DocumentPreviewModal
          applicationId={applicationId}
          instanceId={instanceId}
          document={previewDoc}
          onClose={() => setPreviewDoc(null)}
        />
      )}

      <Card>
        <SectionTitle>Extracted fields ({extractedFields?.length ?? 0})</SectionTitle>
        <div className="flex flex-col gap-1">
          {extractedFields?.map((f) => (
            <div key={f.id} className="flex items-center justify-between px-3 py-2 rounded-lg hover:bg-slate-50">
              <span className="font-mono text-xs text-slate-500 w-40 shrink-0">{f.field_name}</span>
              <span className="text-sm text-slate-900 flex-1">{f.value}</span>
              <ConfidenceBar value={f.confidence} />
            </div>
          ))}
          {extractedFields?.length === 0 && (
            <EmptyState>No extracted fields yet — upload a document to trigger extraction.</EmptyState>
          )}
        </div>
      </Card>
    </div>
  );
}
