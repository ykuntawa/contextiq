"use client";

import { useEffect, useState } from "react";
import { X, Download, FileWarning } from "lucide-react";
import mammoth from "mammoth";
import * as XLSX from "xlsx";
import { api, ApiError, type ApplicationDocument } from "@/lib/api";

type Kind = "pdf" | "image" | "text" | "html" | "unsupported";

const DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

export function DocumentPreviewModal({
  applicationId,
  instanceId,
  document,
  onClose,
}: {
  applicationId: number;
  instanceId: number;
  document: ApplicationDocument;
  onClose: () => void;
}) {
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [error, setError] = useState<string | null>(null);
  const [objectUrl, setObjectUrl] = useState<string | null>(null);
  const [textContent, setTextContent] = useState<string | null>(null);
  const [htmlContent, setHtmlContent] = useState<string | null>(null);
  const [kind, setKind] = useState<Kind>("unsupported");

  useEffect(() => {
    let cancelled = false;
    let createdUrl: string | null = null;

    async function load() {
      setState("loading");
      setError(null);
      try {
        const blob = await api.fetchDocumentBlob(applicationId, instanceId, document.id);
        if (cancelled) return;
        const contentType = document.content_type ?? blob.type;
        const name = document.filename.toLowerCase();

        if (contentType === "application/pdf" || name.endsWith(".pdf")) {
          createdUrl = URL.createObjectURL(blob);
          setObjectUrl(createdUrl);
          setKind("pdf");
        } else if (contentType.startsWith("image/")) {
          createdUrl = URL.createObjectURL(blob);
          setObjectUrl(createdUrl);
          setKind("image");
        } else if (contentType.startsWith("text/") || name.endsWith(".txt")) {
          const text = await blob.text();
          if (cancelled) return;
          setTextContent(text);
          setKind("text");
        } else if (contentType === DOCX_TYPE || name.endsWith(".docx")) {
          const arrayBuffer = await blob.arrayBuffer();
          const result = await mammoth.convertToHtml({ arrayBuffer });
          if (cancelled) return;
          setHtmlContent(result.value);
          setKind("html");
        } else if (contentType === XLSX_TYPE || name.endsWith(".xlsx")) {
          const arrayBuffer = await blob.arrayBuffer();
          const workbook = XLSX.read(arrayBuffer, { type: "array" });
          const sheets = workbook.SheetNames.map(
            (sheetName) =>
              `<h4>${sheetName}</h4>` + XLSX.utils.sheet_to_html(workbook.Sheets[sheetName])
          );
          if (cancelled) return;
          setHtmlContent(sheets.join("<hr />"));
          setKind("html");
        } else {
          createdUrl = URL.createObjectURL(blob);
          setObjectUrl(createdUrl);
          setKind("unsupported");
        }
        if (!cancelled) setState("ready");
      } catch (err) {
        if (cancelled) return;
        setError(err instanceof ApiError ? err.message : "Failed to load document");
        setState("error");
      }
    }

    load();
    return () => {
      cancelled = true;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [applicationId, instanceId, document.id, document.content_type, document.filename]);

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-6"
      onClick={onClose}
    >
      <div
        className="bg-white rounded-xl shadow-2xl w-full max-w-4xl max-h-[85vh] flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200 shrink-0">
          <p className="text-sm font-semibold text-slate-900 truncate pr-4">{document.filename}</p>
          <div className="flex items-center gap-3 shrink-0">
            {objectUrl && (
              <a
                href={objectUrl}
                download={document.filename}
                className="text-slate-400 hover:text-slate-900"
                title="Download"
              >
                <Download size={16} />
              </a>
            )}
            <button onClick={onClose} className="text-slate-400 hover:text-slate-900" title="Close">
              <X size={18} />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-auto bg-slate-50">
          {state === "loading" && (
            <div className="flex items-center justify-center h-full text-sm text-slate-400 py-20">
              Loading preview…
            </div>
          )}

          {state === "error" && (
            <div className="flex flex-col items-center justify-center h-full gap-2 py-20 text-sm text-red-600">
              <FileWarning size={20} />
              {error}
            </div>
          )}

          {state === "ready" && kind === "pdf" && objectUrl && (
            <iframe src={objectUrl} className="w-full h-[75vh] border-0" title={document.filename} />
          )}

          {state === "ready" && kind === "image" && objectUrl && (
            // Blob URLs aren't compatible with next/image's remote-optimization
            // pipeline — a plain <img> is the correct tool here, not a workaround.
            // eslint-disable-next-line @next/next/no-img-element
            <img src={objectUrl} alt={document.filename} className="max-w-full mx-auto block" />
          )}

          {state === "ready" && kind === "text" && (
            <pre className="p-5 text-xs text-slate-800 whitespace-pre-wrap font-mono leading-relaxed">
              {textContent}
            </pre>
          )}

          {state === "ready" && kind === "html" && (
            <div
              className="p-5 m-4 bg-white rounded-lg border border-slate-200 text-sm text-slate-800 leading-relaxed [&_table]:border-collapse [&_table]:my-2 [&_td]:border [&_td]:border-slate-200 [&_td]:px-2 [&_td]:py-1 [&_th]:border [&_th]:border-slate-200 [&_th]:px-2 [&_th]:py-1 [&_th]:bg-slate-50 [&_h4]:font-semibold [&_h4]:text-slate-900 [&_h4]:mt-4 [&_h4]:mb-1"
              dangerouslySetInnerHTML={{ __html: htmlContent ?? "" }}
            />
          )}

          {state === "ready" && kind === "unsupported" && (
            <div className="flex flex-col items-center justify-center h-full gap-3 py-20 text-sm text-slate-500">
              <FileWarning size={20} />
              Preview not available for this file type.
              {objectUrl && (
                <a
                  href={objectUrl}
                  download={document.filename}
                  className="text-indigo-600 font-medium hover:text-indigo-700"
                >
                  Download {document.filename}
                </a>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
