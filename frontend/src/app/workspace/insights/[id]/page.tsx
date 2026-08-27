"use client";

import { useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import useSWR from "swr";
import { ChevronLeft, Check, MessageSquareWarning, Users, Quote, Megaphone } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import { Card, SectionTitle, Badge, EmptyState, Button } from "@/components/ui";
import { api, type InsightDetailRecord, type NotificationRecord } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const SEVERITY_TONE = {
  high: "red",
  medium: "amber",
  low: "emerald",
} as const;

// Tailwind's build-time scanner only picks up literal class strings — see
// workspace/insights/page.tsx for the same reasoning.
const SEVERITY_BAR_CLASS = {
  high: "bg-red-500",
  medium: "bg-amber-500",
  low: "bg-emerald-500",
} as const;

const STATUS_TONE = {
  open: "amber",
  resolved: "emerald",
  disputed: "slate",
  superseded: "neutral",
} as const;

function ComparisonTable({ citations }: { citations: InsightDetailRecord["citations"] }) {
  const byField = new Map<string, InsightDetailRecord["citations"]>();
  for (const citation of citations) {
    const existing = byField.get(citation.field) ?? [];
    existing.push(citation);
    byField.set(citation.field, existing);
  }

  return (
    <div className="flex flex-col gap-2">
      {Array.from(byField.entries()).map(([field, entries]) => {
        const distinctValues = new Set(entries.map((e) => e.value));
        const mismatch = distinctValues.size > 1;
        const description = entries.find((e) => e.description)?.description;
        return (
          <div key={field} className="border border-slate-200 rounded-lg overflow-hidden">
            <div className="px-3 py-2 bg-slate-50 border-b border-slate-200">
              <p className="text-xs font-mono font-medium text-slate-700">{field}</p>
              {description && <p className="text-xs text-slate-500 mt-0.5">{description}</p>}
            </div>
            <div className="divide-y divide-slate-100">
              {entries.map((entry, i) => (
                <div
                  key={i}
                  className={`flex items-center justify-between px-3 py-2 text-sm ${
                    mismatch ? "text-red-700 font-medium" : "text-slate-800"
                  }`}
                >
                  <span className="text-xs text-slate-500 font-normal">{entry.source}</span>
                  <span className="font-mono">{entry.value}</span>
                </div>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function RecordPanel({ label, record }: { label: string; record: Record<string, string | number> }) {
  const entries = Object.entries(record).filter(([key]) => !key.startsWith("_"));
  return (
    <details className="border border-slate-200 rounded-lg">
      <summary className="px-3 py-2 text-sm font-medium text-slate-800 cursor-pointer select-none flex items-center justify-between">
        {label}
        <span className="text-xs text-slate-400 font-normal">{entries.length} fields</span>
      </summary>
      <div className="border-t border-slate-100 divide-y divide-slate-50">
        {entries.map(([key, value]) => (
          <div key={key} className="flex items-center justify-between px-3 py-1.5 text-xs">
            <span className="font-mono text-slate-500">{key}</span>
            <span className="text-slate-800">{String(value)}</span>
          </div>
        ))}
      </div>
    </details>
  );
}

function InsightDetailView({ insightId }: { insightId: number }) {
  const { data: detail, mutate } = useSWR<InsightDetailRecord>(
    ["insight-detail", insightId],
    () => api.getInsightDetail(insightId)
  );
  const { data: notifications, mutate: mutateNotifications } = useSWR<NotificationRecord[]>(
    ["insight-notifications", insightId],
    () => api.getInsightNotifications(insightId)
  );
  const [busy, setBusy] = useState(false);
  const { user: currentUser } = useAuth();
  const isAdmin = currentUser?.role === "Admin";

  async function handleResolve(status: "resolved" | "disputed") {
    setBusy(true);
    try {
      await api.resolveInsight(insightId, status);
      mutate();
    } finally {
      setBusy(false);
    }
  }

  async function handleEscalate() {
    setBusy(true);
    try {
      await api.escalateInsight(insightId);
      mutateNotifications();
    } finally {
      setBusy(false);
    }
  }

  if (!detail) {
    return <p className="text-sm text-slate-400">Loading…</p>;
  }

  // Only high-severity Insights are role-gated (see _GATED_SEVERITY in
  // app/api/insights.py) — Medium/Low stay open to anyone.
  const isGated = detail.severity === "high" && detail.authorized_roles.length > 0;
  const canAct = !isGated || detail.authorized_roles.includes(currentUser?.role ?? "");

  return (
    <div className="max-w-3xl flex flex-col gap-6">
      <div>
        <Link
          href="/workspace/insights"
          className="inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-900 mb-3"
        >
          <ChevronLeft size={14} strokeWidth={2.5} />
          Insights
        </Link>
        <div className="flex items-start gap-3">
          <div className={`w-1 self-stretch rounded-full shrink-0 ${SEVERITY_BAR_CLASS[detail.severity]}`} />
          <div>
            <div className="flex items-center gap-2 mb-1.5">
              <Badge tone={SEVERITY_TONE[detail.severity]}>{detail.severity}</Badge>
              <Badge tone={STATUS_TONE[detail.status]}>{detail.status}</Badge>
              {detail.insight_type === "duplicate" && <Badge tone="red">Possible Duplicate</Badge>}
            </div>
            <h1 className="text-xl font-semibold text-slate-900 tracking-tight">{detail.claim}</h1>
          </div>
        </div>
      </div>

      {detail.status === "open" && canAct && (
        <div className="flex items-center gap-2">
          <Button onClick={() => handleResolve("resolved")} disabled={busy}>
            <Check size={14} />
            Resolve
          </Button>
          <Button variant="secondary" onClick={() => handleResolve("disputed")} disabled={busy}>
            <MessageSquareWarning size={14} />
            Dispute
          </Button>
        </div>
      )}

      {detail.status === "superseded" && (
        <p className="text-sm text-slate-400">
          The underlying data changed after this was found, so it was automatically superseded by a fresh check —
          nobody resolved or disputed it. See the Insights list for the current finding on this record, if any.
        </p>
      )}
      {detail.status === "open" && !canAct && (
        <div className="flex items-center gap-2">
          <p className="text-xs text-slate-400">
            Only {detail.authorized_roles.join(" or ")} can resolve or dispute this.
          </p>
          {isAdmin && (
            <Button variant="ghost" onClick={handleEscalate} disabled={busy}>
              <Megaphone size={14} />
              Escalate
            </Button>
          )}
        </div>
      )}

      {detail.reasoning_prompt && (
        <Card>
          <SectionTitle>The rule that was checked</SectionTitle>
          <div className="flex gap-2 text-sm text-slate-700">
            <Quote size={14} className="text-slate-300 shrink-0 mt-0.5" />
            <p>{detail.reasoning_prompt}</p>
          </div>
        </Card>
      )}

      <Card>
        <SectionTitle>Where the numbers disagree</SectionTitle>
        <ComparisonTable citations={detail.citations} />
      </Card>

      {detail.computation && detail.computation.operation !== "none" && (
        <Card>
          <SectionTitle>Verified computation</SectionTitle>
          <p className="text-sm font-mono text-slate-900">
            {detail.computation.operation}({detail.computation.operands.join(", ")}) = {detail.computation.result}
          </p>
          <p className="text-xs text-slate-400 mt-2">
            This is the only arithmetic independently re-verified against real data. Any
            further total in the claim above (e.g. multiplying by a quantity) is the
            model&apos;s own narrative and hasn&apos;t been separately checked.
          </p>
        </Card>
      )}

      <Card>
        <SectionTitle>Full records</SectionTitle>
        <div className="flex flex-col gap-2">
          <RecordPanel label={detail.source_context_object_name} record={detail.source_record} />
          {detail.related_records.map((group) => (
            <RecordPanel
              key={group.context_object_name}
              label={group.context_object_name}
              record={group.records[0] ?? {}}
            />
          ))}
        </div>
      </Card>

      <Card>
        <SectionTitle>Routed to</SectionTitle>
        {notifications && notifications.length > 0 ? (
          <div className="flex flex-col gap-1.5">
            {notifications.map((n) => (
              <div key={n.id} className="flex items-center gap-2 text-sm text-slate-700">
                <Users size={13} className="text-slate-400 shrink-0" />
                <span className="font-medium">{n.role_label}</span>
                <span className="text-slate-500">
                  {n.recipient_name ?? n.recipient_email ?? n.raw_value}
                  {!n.matched_directory && " (no directory match — raw value shown)"}
                </span>
              </div>
            ))}
          </div>
        ) : (
          <EmptyState>Nobody routed — only high-severity Insights trigger stakeholder routing.</EmptyState>
        )}
      </Card>
    </div>
  );
}

export default function InsightDetailPage() {
  const params = useParams();
  const insightId = Number(params.id);

  return (
    <RequireAuth>
      <InsightDetailView insightId={insightId} />
    </RequireAuth>
  );
}
