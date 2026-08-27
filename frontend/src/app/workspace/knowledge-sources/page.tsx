"use client";

import { useRef, useState, type ChangeEvent } from "react";
import Link from "next/link";
import useSWR from "swr";
import { Upload } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import { PageHeader, Card, SectionTitle, Badge, EmptyState, Select } from "@/components/ui";
import {
  api,
  ApiError,
  type ApplicationDocumentWithChunkCount,
  type InstanceWithApplication,
} from "@/lib/api";

function KnowledgeSourcesWorkspace() {
  const { data: documents, mutate } = useSWR<ApplicationDocumentWithChunkCount[]>(
    "application-documents",
    () => api.listApplicationDocuments()
  );
  const { data: instances } = useSWR<InstanceWithApplication[]>("all-instances-for-upload", () =>
    api.listAllInstances()
  );

  const [selectedInstanceId, setSelectedInstanceId] = useState<number | undefined>(undefined);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  async function handleUpload(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file || !selectedInstanceId) return;
    const instance = instances?.find((i) => i.id === selectedInstanceId);
    if (!instance) return;

    setError(null);
    setUploading(true);
    try {
      await api.uploadDocument(instance.application_id, instance.id, file);
      mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Upload failed");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  return (
    <div className="max-w-3xl">
      <PageHeader
        title="Knowledge Sources"
        description="Every document uploaded across your Applications — the real content /ask searches over."
      />

      <Card className="mb-4">
        <SectionTitle>Upload a document</SectionTitle>
        <div className="flex items-center gap-2 mt-2">
          <Select
            value={selectedInstanceId ?? ""}
            onChange={(e) => setSelectedInstanceId(e.target.value ? Number(e.target.value) : undefined)}
            className="flex-1"
          >
            <option value="">Select which instance this belongs to…</option>
            {(instances ?? []).map((i) => (
              <option key={i.id} value={i.id}>
                #{i.id} · {i.application_name} · {i.state}
              </option>
            ))}
          </Select>
          <label
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-medium transition-colors ${
              selectedInstanceId
                ? "bg-indigo-600 text-white hover:bg-indigo-700 cursor-pointer"
                : "bg-slate-200 text-slate-400 cursor-not-allowed"
            }`}
          >
            <Upload size={14} strokeWidth={2.5} />
            {uploading ? "Uploading…" : "Upload"}
            <input
              ref={fileInputRef}
              type="file"
              className="hidden"
              onChange={handleUpload}
              disabled={!selectedInstanceId || uploading}
            />
          </label>
        </div>
        {error && <p className="text-sm text-red-600 mt-2">{error}</p>}
      </Card>

      <Card>
        <SectionTitle>Documents ({documents?.length ?? 0})</SectionTitle>
        <div className="flex flex-col gap-1 mt-2">
          {documents?.map((doc) => (
            <div
              key={doc.id}
              className="flex items-center justify-between px-3 py-2 rounded-lg hover:bg-slate-50"
            >
              <div>
                <Link
                  href={`/workspace/instances/${doc.application_id}/${doc.application_instance_id}`}
                  className="text-sm text-slate-800 hover:text-indigo-600"
                >
                  {doc.filename}
                </Link>
                <p className="text-xs text-slate-400">
                  {doc.application_name} · {new Date(doc.uploaded_at).toLocaleString()}
                </p>
              </div>
              <Badge tone={doc.chunk_count > 0 ? "emerald" : "neutral"}>
                {doc.chunk_count > 0 ? `Embedded (${doc.chunk_count} chunks)` : "Not yet embedded"}
              </Badge>
            </div>
          ))}
          {documents?.length === 0 && <EmptyState>No documents uploaded yet.</EmptyState>}
        </div>
      </Card>
    </div>
  );
}

export default function KnowledgeSourcesPage() {
  return (
    <RequireAuth>
      <KnowledgeSourcesWorkspace />
    </RequireAuth>
  );
}
