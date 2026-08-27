import { Quote } from "lucide-react";
import { EmptyState } from "@/components/ui";
import { type AskResponse } from "@/lib/api";

export function AskResultView({ result }: { result: AskResponse }) {
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-slate-900">{result.answer}</p>
      <p className="text-xs text-amber-700 bg-amber-50 border border-amber-100 rounded-lg px-3 py-2">
        {result.warning}
      </p>
      {result.citations.length > 0 ? (
        <div className="flex flex-col gap-2">
          {result.citations.map((citation, i) => (
            <div key={i} className="border border-slate-200 rounded-lg px-3 py-2">
              <div className="flex items-center gap-1.5 text-xs text-slate-500 mb-1">
                <Quote size={12} />
                <span className="font-mono">
                  {citation.filename} — excerpt {citation.chunk_index}
                </span>
              </div>
              <p className="text-xs text-slate-600 line-clamp-3">{citation.excerpt}</p>
            </div>
          ))}
        </div>
      ) : (
        <EmptyState>No document excerpts were found for this question.</EmptyState>
      )}
    </div>
  );
}
