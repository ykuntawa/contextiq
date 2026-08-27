"use client";

import { useState, type FormEvent } from "react";
import useSWR from "swr";
import { Plus, ShieldCheck } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import { useAuth } from "@/lib/auth";
import { api, fetcher, ApiError, type RoleRecord } from "@/lib/api";
import { PageHeader, Card, SectionTitle, EmptyState, Button, Input } from "@/components/ui";

function RolesAdmin() {
  const { user } = useAuth();
  const isAdmin = user?.role === "Admin";

  const { data: roles, mutate } = useSWR<RoleRecord[]>("/roles", fetcher);

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await api.createRole({ name, description: description || undefined });
      setName("");
      setDescription("");
      mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add role");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="max-w-2xl">
      <PageHeader
        title="Roles"
        description="The set of valid roles for this tenant — used for user assignment and transition approver_role."
      />

      <Card className="mb-6">
        <SectionTitle>Roles ({roles?.length ?? 0})</SectionTitle>
        <div className="flex flex-col gap-1">
          {roles?.map((role) => (
            <div
              key={role.id}
              className="flex items-center gap-3 px-3 py-2.5 rounded-lg hover:bg-slate-50"
            >
              <div className="w-8 h-8 rounded-lg bg-indigo-50 flex items-center justify-center shrink-0">
                <ShieldCheck size={14} className="text-indigo-600" />
              </div>
              <div>
                <p className="text-sm font-medium text-slate-900">{role.name}</p>
                {role.description && (
                  <p className="text-xs text-slate-400">{role.description}</p>
                )}
              </div>
            </div>
          ))}
          {roles?.length === 0 && <EmptyState>No roles defined yet.</EmptyState>}
        </div>
      </Card>

      {isAdmin && (
        <Card>
          <SectionTitle>Add a custom role</SectionTitle>
          <form onSubmit={handleSubmit} className="flex flex-col gap-3">
            <div className="flex gap-2">
              <Input
                placeholder="Role name (e.g. Procurement Manager)"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="flex-1"
                required
              />
              <Input
                placeholder="Description (optional)"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="flex-1"
              />
              <Button type="submit" disabled={submitting}>
                <Plus size={14} strokeWidth={2.5} />
                Add role
              </Button>
            </div>
            {error && <p className="text-sm text-red-600">{error}</p>}
          </form>
        </Card>
      )}
    </div>
  );
}

export default function RolesPage() {
  return (
    <RequireAuth>
      <RolesAdmin />
    </RequireAuth>
  );
}
