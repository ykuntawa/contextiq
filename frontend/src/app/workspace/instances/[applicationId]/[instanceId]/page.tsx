"use client";

import { use } from "react";
import { RequireAuth } from "@/components/RequireAuth";
import { InstanceDetail } from "@/components/InstanceDetail";

export default function WorkspaceInstanceDetailPage({
  params,
}: {
  params: Promise<{ applicationId: string; instanceId: string }>;
}) {
  const { applicationId, instanceId } = use(params);

  return (
    <RequireAuth>
      <InstanceDetail applicationId={Number(applicationId)} instanceId={Number(instanceId)} />
    </RequireAuth>
  );
}
