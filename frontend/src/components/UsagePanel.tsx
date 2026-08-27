"use client";

import useSWR from "swr";
import { Sparkles } from "lucide-react";
import { api, type ApplicationUsage } from "@/lib/api";
import { Card, SectionTitle, StatTile } from "@/components/ui";

// Shared shape between ApplicationUsage and InstanceUsage — same four
// numbers either way, just rolled up at a different level.
interface UsageLike {
  call_count: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_estimated_cost_usd: number;
}

export function LLMUsageStats({ usage }: { usage: UsageLike }) {
  if (usage.call_count === 0) return null;
  return (
    <Card>
      <SectionTitle>
        <span className="inline-flex items-center gap-1.5">
          <Sparkles size={14} className="text-indigo-500" />
          LLM usage
        </span>
      </SectionTitle>
      <div className="grid grid-cols-4 gap-4">
        <StatTile label={`call${usage.call_count === 1 ? "" : "s"}`} value={String(usage.call_count)} />
        <StatTile label="input tokens" value={usage.total_input_tokens.toLocaleString()} />
        <StatTile label="output tokens" value={usage.total_output_tokens.toLocaleString()} />
        <StatTile label="estimated cost" value={`$${usage.total_estimated_cost_usd.toFixed(4)}`} />
      </div>
    </Card>
  );
}

export function UsagePanel({ applicationId }: { applicationId: number }) {
  const { data: usage } = useSWR<ApplicationUsage>(
    [`usage`, applicationId],
    () => api.getApplicationUsage(applicationId)
  );

  if (!usage) return null;
  return <LLMUsageStats usage={usage} />;
}
