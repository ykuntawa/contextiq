"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import useSWR from "swr";
import { Plus, ChevronRight } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import { PageHeader, Card, Badge, EmptyState, Button, Input } from "@/components/ui";
import { api, fetcher, ApiError, type Application } from "@/lib/api";
import { getTypeVisual } from "@/lib/typeVisuals";

function ApplicationsList() {
  const { data: applications, error, isLoading, mutate } = useSWR<Application[]>(
    "/applications",
    fetcher
  );
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    setSubmitting(true);
    try {
      await api.createApplication({ name, description: description || undefined });
      setName("");
      setDescription("");
      setShowForm(false);
      mutate();
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "Failed to create Application");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div>
      <div className="flex items-start justify-between">
        <PageHeader
          title="Applications"
          description="A document type + its extraction schema + state machine (EP2)."
        />
        <Button onClick={() => setShowForm((v) => !v)}>
          <Plus size={15} strokeWidth={2.5} />
          New Application
        </Button>
      </div>

      {showForm && (
        <Card className="mb-6">
          <form onSubmit={handleCreate} className="flex flex-col gap-3">
            <div className="flex gap-3">
              <Input
                placeholder="Name (e.g. Vendor Contract)"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="flex-1"
                autoFocus
                required
              />
              <Input
                placeholder="Description (optional)"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="flex-1"
              />
              <Button type="submit" disabled={submitting}>
                {submitting ? "Creating…" : "Create"}
              </Button>
            </div>
            {formError && <p className="text-sm text-red-600">{formError}</p>}
          </form>
        </Card>
      )}

      {isLoading && <p className="text-sm text-slate-400">Loading…</p>}
      {error && <p className="text-sm text-red-600">{error.message}</p>}

      <div className="flex flex-col gap-2.5">
        {applications?.map((app) => {
          const visual = getTypeVisual(app.name);
          return (
          <Link key={app.id} href={`/admin/applications/${app.id}`}>
            <Card className="flex items-center justify-between hover:border-indigo-300 hover:shadow-md transition-all group">
              <div className="flex items-center gap-3">
                <div className={`w-9 h-9 rounded-lg ${visual.bg} flex items-center justify-center shrink-0`}>
                  <visual.Icon size={16} className={visual.fg} strokeWidth={2} />
                </div>
                <div>
                  <p className="font-medium text-sm text-slate-900">{app.name}</p>
                  <p className="text-xs text-slate-500">
                    {app.doc_type_name ?? "no doc type set"}
                    {app.description && ` — ${app.description}`}
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-3">
                <Badge tone={app.status === "live" ? "emerald" : "neutral"}>{app.status}</Badge>
                <ChevronRight
                  size={16}
                  className="text-slate-300 group-hover:text-slate-400 transition-colors"
                />
              </div>
            </Card>
          </Link>
          );
        })}
        {applications?.length === 0 && (
          <EmptyState>No Applications yet — create one above.</EmptyState>
        )}
      </div>
    </div>
  );
}

export default function ApplicationsPage() {
  return (
    <RequireAuth>
      <ApplicationsList />
    </RequireAuth>
  );
}
