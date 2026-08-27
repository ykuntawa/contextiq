"use client";

import { useState, type FormEvent } from "react";
import useSWR from "swr";
import { Plus, ArrowRight, ShieldCheck, Trash2, AlertTriangle, Pencil, Check } from "lucide-react";
import {
  api,
  fetcher,
  ApiError,
  type FieldDefinition,
  type StateDefinition,
  type TransitionRule,
  type RoleRecord,
} from "@/lib/api";
import { Card, SectionTitle, Badge, EmptyState, Button, Select } from "@/components/ui";
import { ConditionBuilder } from "@/components/ConditionBuilder";

function TransitionRow({
  transition,
  states,
  roles,
  isInvalid,
  applicationId,
  onChanged,
  onDelete,
}: {
  transition: TransitionRule;
  states: StateDefinition[];
  roles: RoleRecord[];
  isInvalid: boolean;
  applicationId: number;
  onChanged: () => void;
  onDelete: (id: number) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [fromState, setFromState] = useState(transition.from_state);
  const [toState, setToState] = useState(transition.to_state);
  const [changingCondition, setChangingCondition] = useState(false);
  const [conditionExpr, setConditionExpr] = useState<string | undefined>(undefined);
  const [requiresApproval, setRequiresApproval] = useState(transition.requires_approval);
  const [approverRole, setApproverRole] = useState(transition.approver_role ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSave() {
    setError(null);
    setSaving(true);
    try {
      await api.updateTransition(applicationId, transition.id, {
        from_state: fromState,
        to_state: toState,
        ...(changingCondition ? { condition_expr: conditionExpr || undefined } : {}),
        requires_approval: requiresApproval,
        approver_role: requiresApproval ? approverRole || undefined : undefined,
      });
      setEditing(false);
      setChangingCondition(false);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save");
    } finally {
      setSaving(false);
    }
  }

  if (editing) {
    return (
      <div className="px-3 py-2.5 rounded-lg bg-slate-50 flex flex-col gap-2">
        <div className="flex gap-2">
          <Select value={fromState} onChange={(e) => setFromState(e.target.value)} className="flex-1 text-xs">
            {states.map((s) => (
              <option key={s.id} value={s.name}>
                {s.name}
              </option>
            ))}
          </Select>
          <Select value={toState} onChange={(e) => setToState(e.target.value)} className="flex-1 text-xs">
            {states.map((s) => (
              <option key={s.id} value={s.name}>
                {s.name}
              </option>
            ))}
          </Select>
        </div>
        {!changingCondition ? (
          <div className="flex items-center gap-2 text-xs text-slate-600">
            Condition: <span className="font-mono">{transition.condition_expr ?? "none"}</span>
            <button
              type="button"
              onClick={() => setChangingCondition(true)}
              className="text-indigo-600 hover:text-indigo-800"
            >
              Change
            </button>
          </div>
        ) : (
          <div>
            <p className="text-xs text-slate-400 mb-1.5">New condition (replaces the current one)</p>
            <ConditionBuilder fields={[]} onChange={setConditionExpr} />
          </div>
        )}
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-1.5 text-xs text-slate-600 cursor-pointer">
            <input
              type="checkbox"
              checked={requiresApproval}
              onChange={(e) => setRequiresApproval(e.target.checked)}
            />
            Requires approval
          </label>
          {requiresApproval && (
            <Select
              value={approverRole}
              onChange={(e) => setApproverRole(e.target.value)}
              className="flex-1 text-xs"
            >
              <option value="">approver role…</option>
              {roles.map((r) => (
                <option key={r.id} value={r.name}>
                  {r.name}
                </option>
              ))}
            </Select>
          )}
        </div>
        {error && <p className="text-xs text-red-600">{error}</p>}
        <div className="flex items-center gap-2">
          <Button onClick={handleSave} disabled={saving}>
            <Check size={13} strokeWidth={2.5} />
            Save
          </Button>
          <Button variant="secondary" onClick={() => setEditing(false)}>
            Cancel
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex items-center justify-between px-3 py-2 rounded-lg hover:bg-slate-50 group">
      <div className="flex items-center gap-2 text-sm text-slate-800">
        {isInvalid && (
          <span title="References a deleted state — no longer resolvable">
            <AlertTriangle size={13} className="text-red-500" />
          </span>
        )}
        <span className={isInvalid ? "line-through text-slate-400" : ""}>{transition.from_state}</span>
        <ArrowRight size={13} className="text-slate-300" />
        <span className={isInvalid ? "line-through text-slate-400" : "font-medium"}>
          {transition.to_state}
        </span>
        {transition.condition_expr && (
          <span className="font-mono text-xs text-slate-400 ml-1">{transition.condition_expr}</span>
        )}
      </div>
      <div className="flex items-center gap-2">
        {transition.requires_approval ? (
          <Badge tone="amber">
            <ShieldCheck size={11} className="mr-1" strokeWidth={2.5} />
            {transition.approver_role}
          </Badge>
        ) : (
          <span className="text-xs text-slate-400">automatic</span>
        )}
        <button
          onClick={() => setEditing(true)}
          className="opacity-0 group-hover:opacity-100 text-slate-400 hover:text-indigo-600 transition-opacity"
          title="Edit transition"
        >
          <Pencil size={13} />
        </button>
        <button
          onClick={() => onDelete(transition.id)}
          className="opacity-0 group-hover:opacity-100 text-slate-400 hover:text-red-600 transition-opacity"
          title="Delete transition"
        >
          <Trash2 size={13} />
        </button>
      </div>
    </div>
  );
}

export function TransitionsPanel({ applicationId }: { applicationId: number }) {
  const { data: transitions, mutate } = useSWR<TransitionRule[]>(
    `/applications/${applicationId}/transitions`,
    fetcher
  );
  const { data: states } = useSWR<StateDefinition[]>(
    `/applications/${applicationId}/states`,
    fetcher
  );
  const { data: fields } = useSWR<FieldDefinition[]>(
    `/applications/${applicationId}/fields`,
    fetcher
  );
  const { data: roles } = useSWR<RoleRecord[]>("/roles", fetcher);
  const validStateNames = new Set(states?.map((s) => s.name) ?? []);

  const [fromState, setFromState] = useState("");
  const [toState, setToState] = useState("");
  const [conditionExpr, setConditionExpr] = useState("");
  const [conditionBuilderKey, setConditionBuilderKey] = useState(0);
  const [requiresApproval, setRequiresApproval] = useState(false);
  const [approverRole, setApproverRole] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await api.createTransition(applicationId, {
        from_state: fromState,
        to_state: toState,
        condition_expr: conditionExpr || undefined,
        requires_approval: requiresApproval,
        approver_role: requiresApproval ? approverRole || undefined : undefined,
      });
      setConditionExpr("");
      setConditionBuilderKey((k) => k + 1);
      setRequiresApproval(false);
      setApproverRole("");
      mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add transition");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDelete(transitionId: number) {
    setError(null);
    try {
      await api.deleteTransition(applicationId, transitionId);
      mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete transition");
    }
  }

  return (
    <Card>
      <SectionTitle>Transitions ({transitions?.length ?? 0})</SectionTitle>

      <div className="flex flex-col gap-1.5 mb-4">
        {transitions?.map((t) => {
          const isInvalid =
            states !== undefined &&
            (!validStateNames.has(t.from_state) || !validStateNames.has(t.to_state));
          return (
            <TransitionRow
              key={t.id}
              transition={t}
              states={states ?? []}
              roles={roles ?? []}
              isInvalid={isInvalid}
              applicationId={applicationId}
              onChanged={mutate}
              onDelete={handleDelete}
            />
          );
        })}
        {transitions?.length === 0 && <EmptyState>No transitions defined yet.</EmptyState>}
      </div>

      <form onSubmit={handleSubmit} className="flex flex-col gap-2.5 border-t border-slate-100 pt-4">
        <div className="flex gap-2">
          <Select
            value={fromState}
            onChange={(e) => setFromState(e.target.value)}
            className="flex-1"
            required
          >
            <option value="">from state…</option>
            {states?.map((s) => (
              <option key={s.id} value={s.name}>
                {s.name}
              </option>
            ))}
          </Select>
          <Select
            value={toState}
            onChange={(e) => setToState(e.target.value)}
            className="flex-1"
            required
          >
            <option value="">to state…</option>
            {states?.map((s) => (
              <option key={s.id} value={s.name}>
                {s.name}
              </option>
            ))}
          </Select>
        </div>
        <div>
          <p className="text-xs text-slate-400 mb-1.5">Condition (optional)</p>
          <ConditionBuilder key={conditionBuilderKey} fields={fields ?? []} onChange={setConditionExpr} />
        </div>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-1.5 text-xs text-slate-600 cursor-pointer">
            <input
              type="checkbox"
              checked={requiresApproval}
              onChange={(e) => setRequiresApproval(e.target.checked)}
            />
            Requires approval
          </label>
          {requiresApproval && (
            <Select
              value={approverRole}
              onChange={(e) => setApproverRole(e.target.value)}
              className="flex-1 text-xs"
              required
            >
              <option value="">approver role…</option>
              {roles?.map((r) => (
                <option key={r.id} value={r.name}>
                  {r.name}
                </option>
              ))}
            </Select>
          )}
        </div>
        {error && <p className="text-xs text-red-600">{error}</p>}
        <Button type="submit" disabled={submitting} className="self-start">
          <Plus size={14} strokeWidth={2.5} />
          Add transition
        </Button>
      </form>
    </Card>
  );
}
