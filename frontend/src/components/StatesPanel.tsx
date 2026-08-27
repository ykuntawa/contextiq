"use client";

import { useState, type FormEvent } from "react";
import useSWR from "swr";
import { Plus, ChevronRight, X, ShieldAlert, Flag } from "lucide-react";
import { api, fetcher, ApiError, type StateDefinition } from "@/lib/api";
import { Card, SectionTitle, Badge, EmptyState, Button, Input } from "@/components/ui";

export function StatesPanel({ applicationId }: { applicationId: number }) {
  const { data: states, mutate } = useSWR<StateDefinition[]>(
    `/applications/${applicationId}/states`,
    fetcher
  );
  const [name, setName] = useState("");
  const [isTerminal, setIsTerminal] = useState(false);
  const [isRejectionState, setIsRejectionState] = useState(false);
  const [isInitial, setIsInitial] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await api.createState(applicationId, {
        name,
        is_terminal: isTerminal,
        is_rejection_state: isRejectionState,
        is_initial: isInitial,
      });
      setName("");
      setIsTerminal(false);
      setIsRejectionState(false);
      setIsInitial(false);
      mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add state");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDelete(stateId: number) {
    setError(null);
    try {
      await api.deleteState(applicationId, stateId);
      mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete state");
    }
  }

  async function handleToggle(state: StateDefinition, flag: "is_initial" | "is_rejection_state") {
    setError(null);
    try {
      // Toggling off just unsets this one; toggling on relies on the
      // backend to unset any other holder of the same flag.
      await api.updateState(applicationId, state.id, { [flag]: !state[flag] });
      mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update state");
    }
  }

  return (
    <Card>
      <SectionTitle>States ({states?.length ?? 0})</SectionTitle>

      <div className="flex flex-wrap items-center gap-1.5 mb-4">
        {states?.map((s, i) => (
          <div key={s.id} className="flex items-center gap-1.5 group">
            <Badge tone={s.is_terminal ? "slate" : "indigo"}>
              <button
                onClick={() => handleToggle(s, "is_initial")}
                title={s.is_initial ? "Initial state (click to unset)" : "Mark as initial state"}
                className={`mr-1 ${s.is_initial ? "text-emerald-500" : "text-current opacity-30 hover:opacity-70"}`}
              >
                <Flag size={11} strokeWidth={2.5} />
              </button>
              <button
                onClick={() => handleToggle(s, "is_rejection_state")}
                title={
                  s.is_rejection_state
                    ? "Rejection target (click to unset)"
                    : "Mark as rejection target"
                }
                className={`mr-1 ${s.is_rejection_state ? "text-red-500" : "text-current opacity-30 hover:opacity-70"}`}
              >
                <ShieldAlert size={11} strokeWidth={2.5} />
              </button>
              {s.name}
              <button
                onClick={() => handleDelete(s.id)}
                className="ml-1.5 opacity-0 group-hover:opacity-100 text-slate-400 hover:text-red-600 transition-opacity"
                title="Delete state"
              >
                <X size={11} strokeWidth={2.5} />
              </button>
            </Badge>
            {i < states.length - 1 && <ChevronRight size={13} className="text-slate-300" />}
          </div>
        ))}
        {states?.length === 0 && <EmptyState>No states defined yet.</EmptyState>}
      </div>

      <form onSubmit={handleSubmit} className="flex flex-col gap-2 border-t border-slate-100 pt-4">
        <div className="flex gap-2 items-center flex-wrap">
          <Input
            placeholder="State name (e.g. Draft)"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="flex-1"
            required
          />
          <label className="flex items-center gap-1.5 text-xs text-slate-600 whitespace-nowrap cursor-pointer">
            <input type="checkbox" checked={isTerminal} onChange={(e) => setIsTerminal(e.target.checked)} />
            Terminal
          </label>
          <label className="flex items-center gap-1.5 text-xs text-slate-600 whitespace-nowrap cursor-pointer">
            <input
              type="checkbox"
              checked={isInitial}
              onChange={(e) => setIsInitial(e.target.checked)}
            />
            Initial state
          </label>
          <label className="flex items-center gap-1.5 text-xs text-slate-600 whitespace-nowrap cursor-pointer">
            <input
              type="checkbox"
              checked={isRejectionState}
              onChange={(e) => setIsRejectionState(e.target.checked)}
            />
            Rejection target
          </label>
          <Button type="submit" disabled={submitting}>
            <Plus size={14} strokeWidth={2.5} />
            Add state
          </Button>
        </div>
        {isInitial && (
          <p className="text-xs text-slate-400">
            New instances always start here — only one initial state per Application, marking this one will unset any other.
          </p>
        )}
        {isRejectionState && (
          <p className="text-xs text-slate-400">
            Only one state per Application can be the rejection target — marking this one will unset any other.
          </p>
        )}
      </form>
      <p className="text-xs text-slate-400 mt-2">
        Click the flag/shield icons on a state to mark it initial or the rejection target. Approval
        gating is configured per-transition below, not on the state.
      </p>
      {error && <p className="text-xs text-red-600 mt-2">{error}</p>}
    </Card>
  );
}
