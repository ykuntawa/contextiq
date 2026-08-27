"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import useSWR from "swr";
import { PlayCircle, Clock, X, Loader2, CheckCircle2, XCircle, AlertTriangle } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import {
  api,
  fetcher,
  ApiError,
  type ReasoningSchedule,
  type ReasoningJobRun,
  type ReasoningJobRunDetail,
  type ReasoningJobRunLogEntry,
  type ReasoningSweepEstimate,
} from "@/lib/api";
import { PageHeader, Card, SectionTitle, Badge, Button, Select, EmptyState } from "@/components/ui";

function pad(n: number): string {
  return n.toString().padStart(2, "0");
}

function formatTimestamp(iso: string): string {
  return new Date(iso + "Z").toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

const TRIGGER_LABEL: Record<ReasoningJobRun["trigger"], string> = {
  scheduled: "Scheduled",
  manual: "Manual",
  extraction: "New document",
};

function statusBadge(status: ReasoningJobRun["status"]) {
  if (status === "running") {
    return (
      <Badge tone="amber">
        <span className="inline-flex items-center gap-1">
          <Loader2 size={11} className="animate-spin" />
          Running
        </span>
      </Badge>
    );
  }
  return status === "completed" ? <Badge tone="emerald">Completed</Badge> : <Badge tone="red">Failed</Badge>;
}

function ScheduleCard() {
  const { data: schedule, mutate } = useSWR<ReasoningSchedule>("/reasoning-job/schedule", fetcher);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function update(next: Partial<{ enabled: boolean; hour: number; minute: number }>) {
    if (!schedule) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await api.setReasoningSchedule({
        enabled: schedule.enabled,
        hour: schedule.hour,
        minute: schedule.minute,
        ...next,
      });
      mutate(updated, false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save schedule");
    } finally {
      setSaving(false);
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
  }

  if (!schedule) return null;

  return (
    <Card className="mb-6">
      <SectionTitle>Schedule</SectionTitle>
      <form onSubmit={handleSubmit} className="flex flex-wrap items-center gap-4">
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={schedule.enabled}
            onChange={(e) => update({ enabled: e.target.checked })}
            className="rounded border-slate-300"
          />
          Enabled
        </label>

        <label className="flex items-center gap-2 text-sm text-slate-700">
          <Clock size={14} className="text-slate-400" />
          Runs daily at
          <Select
            value={schedule.hour}
            onChange={(e) => update({ hour: Number(e.target.value) })}
            className="w-auto"
          >
            {Array.from({ length: 24 }, (_, h) => (
              <option key={h} value={h}>
                {pad(h)}
              </option>
            ))}
          </Select>
          :
          <Select
            value={schedule.minute}
            onChange={(e) => update({ minute: Number(e.target.value) })}
            className="w-auto"
          >
            {[0, 15, 30, 45].map((m) => (
              <option key={m} value={m}>
                {pad(m)}
              </option>
            ))}
          </Select>
          <span className="text-slate-400">UTC</span>
        </label>

        {saving && <span className="text-xs text-slate-400">Saving…</span>}
      </form>
      {error && <p className="text-sm text-red-600 mt-2">{error}</p>}
      <p className="text-xs text-slate-400 mt-3">
        Checked every 15 minutes — a saved time takes effect on the next matching tick, not instantly. New
        documents (e.g. an uploaded invoice) also trigger an immediate check on their own, independent of this
        schedule.
      </p>
    </Card>
  );
}

function LogField({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <p className="text-[10px] font-semibold text-slate-400 uppercase tracking-wide">{label}</p>
      <p className="text-xs text-slate-700 mt-0.5">{children}</p>
    </div>
  );
}

function LogEntryCard({ entry }: { entry: ReasoningJobRunLogEntry }) {
  const statusMeta =
    entry.status === "created"
      ? { icon: CheckCircle2, color: "text-emerald-600", label: "Verified" }
      : entry.status === "rejected"
        ? { icon: XCircle, color: "text-red-500", label: `Failed — ${entry.category_label ?? "Verification failed"}` }
        : { icon: AlertTriangle, color: "text-amber-500", label: "Skipped" };
  const Icon = statusMeta.icon;

  return (
    <div className="bg-white rounded-lg border border-slate-200 px-3.5 py-3">
      <div className="flex items-center justify-between mb-2">
        <div className="flex items-center gap-1.5">
          <Icon size={14} className={statusMeta.color} />
          <span className={`text-xs font-semibold ${statusMeta.color}`}>{statusMeta.label}</span>
        </div>
        <span className="text-[11px] text-slate-400 font-mono tabular-nums">
          {new Date(entry.at + "Z").toLocaleTimeString()}
        </span>
      </div>
      <p className="text-[11px] text-slate-500 mb-2">{entry.check_label}</p>

      <div className="flex flex-col gap-1.5">
        {entry.status === "created" && <LogField label="What was found">{entry.message}</LogField>}
        {entry.status === "rejected" && entry.ai_said && <LogField label="What the AI said">{entry.ai_said}</LogField>}
        {entry.status === "rejected" && entry.we_verified && (
          <LogField label="What we verified">{entry.we_verified}</LogField>
        )}
        {entry.status === "rejected" && (
          <LogField label="Why it failed">{entry.why_it_failed ?? entry.message}</LogField>
        )}
        {entry.status === "error" && <LogField label="What happened">{entry.message}</LogField>}
        {!!entry.evidence?.length && (
          <LogField label="Evidence">
            <span className="font-mono text-[11px]">{entry.evidence.join("  ·  ")}</span>
          </LogField>
        )}
        {entry.detail && (
          <LogField label="Technical detail">
            <span className="font-mono text-[11px] text-slate-400">{entry.detail}</span>
          </LogField>
        )}
      </div>
    </div>
  );
}

function RunDetailModal({ runId, onClose }: { runId: number; onClose: () => void }) {
  const { data: run } = useSWR<ReasoningJobRunDetail>(
    `/reasoning-job/runs/${runId}`,
    () => api.getReasoningJobRun(runId),
    { refreshInterval: (latest) => (latest?.status === "running" ? 1500 : 0) }
  );

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-6" onClick={onClose}>
      <div
        className="bg-white rounded-xl shadow-2xl w-full max-w-xl max-h-[80vh] flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200 shrink-0">
          <div className="flex items-center gap-2.5">
            <p className="text-sm font-semibold text-slate-900">Run #{runId}</p>
            {run && statusBadge(run.status)}
          </div>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-900" title="Close">
            <X size={18} />
          </button>
        </div>

        <div className="flex-1 overflow-auto bg-slate-50 p-4">
          {!run && <p className="text-sm text-slate-400">Loading…</p>}
          {run && (
            <>
              <div className="grid grid-cols-4 gap-3 mb-4">
                <div className="bg-white rounded-lg border border-slate-200 px-3 py-2">
                  <p className="text-[11px] text-slate-400 uppercase tracking-wide">Trigger</p>
                  <p className="text-sm font-medium text-slate-900">{TRIGGER_LABEL[run.trigger]}</p>
                </div>
                <div className="bg-white rounded-lg border border-slate-200 px-3 py-2">
                  <p className="text-[11px] text-slate-400 uppercase tracking-wide">Checked</p>
                  <p className="text-sm font-medium text-slate-900 tabular-nums">{run.candidates_checked}</p>
                </div>
                <div className="bg-white rounded-lg border border-slate-200 px-3 py-2">
                  <p className="text-[11px] text-slate-400 uppercase tracking-wide">Created</p>
                  <p className="text-sm font-medium text-emerald-700 tabular-nums">{run.insights_created}</p>
                </div>
                <div className="bg-white rounded-lg border border-slate-200 px-3 py-2">
                  <p className="text-[11px] text-slate-400 uppercase tracking-wide">Rejected</p>
                  <p className="text-sm font-medium text-slate-400 tabular-nums">{run.insights_rejected}</p>
                </div>
              </div>

              {run.error_summary && (
                <div className="bg-red-50 border border-red-200 rounded-lg px-3 py-2 mb-4 text-sm text-red-700">
                  {run.error_summary}
                </div>
              )}

              <p className="text-xs font-semibold text-slate-500 uppercase tracking-wide mb-2">Log</p>
              {run.log.length === 0 && (
                <EmptyState>
                  {run.status === "running" ? "Starting…" : "No checks were run — nothing configured yet for this record."}
                </EmptyState>
              )}
              {run.log.length > 0 && (
                <div className="flex flex-col gap-2.5">
                  {run.log.map((entry, i) => (
                    <LogEntryCard key={i} entry={entry} />
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function SweepEstimateLine() {
  const { data: estimate } = useSWR<ReasoningSweepEstimate>(
    "/reasoning-job/estimate",
    fetcher,
    { refreshInterval: 10000 }
  );

  if (!estimate) return null;

  if (estimate.pending_checks === 0) {
    return <p className="text-xs text-slate-400 mb-3">Nothing pending — every configured check is already up to date.</p>;
  }

  const cap = estimate.max_output_tokens_per_check;
  const typical = estimate.typical_output_tokens_per_check;
  return (
    <p className="text-xs text-slate-400 mb-3">
      <span className="font-medium text-slate-600">{estimate.pending_checks}</span> check
      {estimate.pending_checks === 1 ? "" : "s"} pending — ~
      <span className="font-medium text-slate-600 tabular-nums">
        {estimate.estimated_input_tokens.toLocaleString()}
      </span>{" "}
      input tokens estimated
      {typical != null && (
        <>
          , typically ~<span className="font-medium text-slate-600 tabular-nums">{(typical * estimate.pending_checks).toLocaleString()}</span> output
          tokens based on past runs ({typical.toLocaleString()}/check)
        </>
      )}
      {cap != null && (
        <>
          , up to <span className="font-medium text-slate-600 tabular-nums">{(cap * estimate.pending_checks).toLocaleString()}</span> output
          tokens worst-case ({cap.toLocaleString()}/check)
        </>
      )}
      . {typical != null ? "The worst-case is a hard ceiling, not what usually happens." : "Actual output is usually far below the cap — it can only be bounded in advance, not predicted."}
    </p>
  );
}

function RunHistory() {
  const { data: runs, isLoading, mutate } = useSWR<ReasoningJobRun[]>("/reasoning-job/runs", fetcher, {
    refreshInterval: (latest) => (latest?.some((r) => r.status === "running") ? 2000 : 5000),
  });
  const [triggering, setTriggering] = useState(false);
  const [triggerError, setTriggerError] = useState<string | null>(null);
  const [openRunId, setOpenRunId] = useState<number | null>(null);

  async function handleRunNow() {
    setTriggering(true);
    setTriggerError(null);
    try {
      await api.runReasoningJobNow();
      setTimeout(mutate, 800);
    } catch (err) {
      setTriggerError(err instanceof ApiError ? err.message : "Failed to trigger run");
    } finally {
      setTriggering(false);
    }
  }

  return (
    <Card>
      <div className="flex items-center justify-between mb-1">
        <SectionTitle>Recent runs</SectionTitle>
        <Button variant="secondary" onClick={handleRunNow} disabled={triggering}>
          <PlayCircle size={15} />
          {triggering ? "Starting…" : "Run now"}
        </Button>
      </div>
      <SweepEstimateLine />
      {triggerError && <p className="text-sm text-red-600 mb-3">{triggerError}</p>}

      {isLoading && <p className="text-sm text-slate-400">Loading…</p>}
      {runs && runs.length === 0 && (
        <EmptyState>No runs yet — click &ldquo;Run now&rdquo; or wait for the next scheduled sweep.</EmptyState>
      )}
      {runs && runs.length > 0 && (
        <div className="overflow-x-auto -mx-1">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-slate-400 uppercase tracking-wide">
                <th className="px-1 py-2 font-medium">Started</th>
                <th className="px-1 py-2 font-medium">Trigger</th>
                <th className="px-1 py-2 font-medium">Status</th>
                <th className="px-1 py-2 font-medium text-right">Checked</th>
                <th className="px-1 py-2 font-medium text-right">Created</th>
                <th className="px-1 py-2 font-medium text-right">Rejected</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr
                  key={run.id}
                  className="border-t border-slate-100 cursor-pointer hover:bg-slate-50"
                  onClick={() => setOpenRunId(run.id)}
                >
                  <td className="px-1 py-2.5 text-slate-700">{formatTimestamp(run.started_at)}</td>
                  <td className="px-1 py-2.5">
                    <Badge tone={run.trigger === "manual" ? "indigo" : "neutral"}>
                      {TRIGGER_LABEL[run.trigger]}
                    </Badge>
                  </td>
                  <td className="px-1 py-2.5">
                    {statusBadge(run.status)}
                    {run.error_summary && (
                      <p className="text-xs text-red-500 mt-1 max-w-xs truncate" title={run.error_summary}>
                        {run.error_summary}
                      </p>
                    )}
                  </td>
                  <td className="px-1 py-2.5 text-right tabular-nums text-slate-700">{run.candidates_checked}</td>
                  <td className="px-1 py-2.5 text-right tabular-nums text-emerald-700 font-medium">{run.insights_created}</td>
                  <td className="px-1 py-2.5 text-right tabular-nums text-slate-400">{run.insights_rejected}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {openRunId !== null && <RunDetailModal runId={openRunId} onClose={() => setOpenRunId(null)} />}
    </Card>
  );
}

function ReasoningJobSettings() {
  return (
    <div className="max-w-2xl">
      <PageHeader
        title="Reasoning Job"
        description="The scheduled sweep that runs the Insight pipeline automatically across every confirmed relationship and self-check, instead of only on a manual click."
      />
      <ScheduleCard />
      <RunHistory />
    </div>
  );
}

export default function ReasoningJobPage() {
  return (
    <RequireAuth>
      <ReasoningJobSettings />
    </RequireAuth>
  );
}
