"use client";

import { useState } from "react";
import Link from "next/link";
import useSWR from "swr";
import { Check, MessageSquareWarning, Users, ArrowRight, Megaphone } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import { PageHeader, Card, Badge, EmptyState, Button, StatTile, StatTileRow } from "@/components/ui";
import { api, fetcher, type InsightRecord, type NotificationRecord } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const SEVERITY_TONE = {
  high: "red",
  medium: "amber",
  low: "emerald",
} as const;

// Tailwind's build-time scanner only picks up literal class name strings —
// a template-literal class like `bg-${x}-500` would silently produce no
// CSS at all, since nothing evaluates the JS to see what it resolves to.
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

const FILTERS = [
  { label: "All", value: undefined },
  { label: "Open", value: "open" },
  { label: "Resolved", value: "resolved" },
  { label: "Disputed", value: "disputed" },
  { label: "Superseded", value: "superseded" },
] as const;

function InsightCard({ insight, onChange }: { insight: InsightRecord; onChange: () => void }) {
  const [busy, setBusy] = useState(false);
  const { user: currentUser } = useAuth();
  const isAdmin = currentUser?.role === "Admin";
  // Only high-severity Insights are role-gated (see _GATED_SEVERITY in
  // app/api/insights.py) — Medium/Low stay open to anyone, and an empty
  // authorized_roles means nothing's configured to gate against either.
  const isGated = insight.severity === "high" && insight.authorized_roles.length > 0;
  const canAct = !isGated || insight.authorized_roles.includes(currentUser?.role ?? "");
  // Stakeholder routing only ever fires for high-severity Insights (see
  // app/services/stakeholder_routing.py) — no point fetching for the rest.
  const { data: notifications } = useSWR<NotificationRecord[]>(
    insight.severity === "high" ? ["insight-notifications", insight.id] : null,
    () => api.getInsightNotifications(insight.id)
  );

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
      onChange();
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="flex gap-3">
      <div className={`w-1 rounded-full shrink-0 ${SEVERITY_BAR_CLASS[insight.severity]}`} />
      <div className="flex-1 min-w-0">
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2 mb-1">
              <Badge tone={SEVERITY_TONE[insight.severity]}>{insight.severity}</Badge>
              <Badge tone={STATUS_TONE[insight.status]}>{insight.status}</Badge>
              {insight.insight_type === "duplicate" && <Badge tone="red">Possible Duplicate</Badge>}
            </div>
            <p className="text-sm text-slate-900">{insight.claim}</p>
          </div>
          {insight.status === "open" && canAct && (
            <div className="flex items-center gap-2 shrink-0">
              <Button variant="secondary" onClick={() => handleResolve("resolved")} disabled={busy}>
                <Check size={14} />
                Resolve
              </Button>
              <Button variant="ghost" onClick={() => handleResolve("disputed")} disabled={busy}>
                <MessageSquareWarning size={14} />
                Dispute
              </Button>
            </div>
          )}
          {insight.status === "open" && !canAct && isAdmin && (
            <Button variant="ghost" onClick={handleEscalate} disabled={busy}>
              <Megaphone size={14} />
              Escalate
            </Button>
          )}
        </div>

        {insight.status === "open" && isGated && (
          <p className="text-xs text-slate-400 mt-1">
            {canAct
              ? `You can act on this as ${currentUser?.role}.`
              : `Only ${insight.authorized_roles.join(" or ")} can resolve or dispute this.`}
          </p>
        )}

        <div className="mt-3 bg-slate-50 border border-slate-100 rounded-lg divide-y divide-slate-100 overflow-hidden">
          {insight.citations.map((citation, i) => (
            <div key={i} className="flex items-center justify-between px-3 py-1.5 text-xs">
              <span className="font-mono text-slate-500">
                {citation.source}.{citation.field}
              </span>
              <span className="font-mono font-semibold text-slate-800 tabular-nums">{citation.value}</span>
            </div>
          ))}
          {insight.computation && (
            <div className="flex items-center justify-between px-3 py-1.5 text-xs bg-slate-100/60">
              <span className="font-mono text-slate-500">
                {insight.computation.operation}({insight.computation.operands.join(", ")})
              </span>
              <span className="font-mono font-semibold text-indigo-700 tabular-nums">
                = {insight.computation.result}
              </span>
            </div>
          )}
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

        <Link
          href={`/workspace/insights/${insight.id}`}
          className="mt-2.5 inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:text-indigo-700"
        >
          View details
          <ArrowRight size={12} strokeWidth={2.5} />
        </Link>
      </div>
    </Card>
  );
}

function InsightsWorkspace() {
  const [filter, setFilter] = useState<string | undefined>(undefined);
  const { data: insights, mutate } = useSWR<InsightRecord[]>(
    `/insights${filter ? `?status_filter=${filter}` : ""}`,
    fetcher
  );
  // Unfiltered, for the stat row — the filter chips below control the list,
  // not the at-a-glance counts, so these should stay stable regardless of
  // which chip is selected.
  const { data: allInsights } = useSWR<InsightRecord[]>("/insights", fetcher);

  return (
    <div className="max-w-3xl">
      <PageHeader
        title="Insights"
        description="What ContextIQ has found across your records — every citation here has been independently re-verified against real data before being saved."
      />

      <StatTileRow>
        <StatTile label="Total" value={String(allInsights?.length ?? "—")} />
        <StatTile
          label="Open"
          value={String(allInsights?.filter((i) => i.status === "open").length ?? 0)}
        />
        <StatTile
          label="High severity"
          value={String(allInsights?.filter((i) => i.severity === "high").length ?? 0)}
        />
      </StatTileRow>

      <div className="flex items-center gap-2 mb-4">
        {FILTERS.map(({ label, value }) => (
          <button
            key={label}
            onClick={() => setFilter(value)}
            className={`text-xs px-3 py-1.5 rounded-lg border ${
              filter === value
                ? "bg-indigo-50 border-indigo-200 text-indigo-700 font-medium"
                : "border-slate-200 text-slate-500"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="flex flex-col gap-3">
        {insights?.map((insight) => (
          <InsightCard key={insight.id} insight={insight} onChange={mutate} />
        ))}
        {insights?.length === 0 && (
          <EmptyState>
            No Insights yet — generate one from a Context Object&apos;s relationship in Admin.
          </EmptyState>
        )}
      </div>
    </div>
  );
}

export default function InsightsPage() {
  return (
    <RequireAuth>
      <InsightsWorkspace />
    </RequireAuth>
  );
}
