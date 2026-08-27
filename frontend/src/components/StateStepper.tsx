"use client";

import { Check } from "lucide-react";
import type { StateDefinition, TransitionRule, Approval } from "@/lib/api";

/**
 * Branch-aware visualization of an Application's full state flow, built from
 * the real TransitionRule graph — not a flat guess at ordering. States are
 * laid out in columns by rank (shortest-path distance from the is_initial
 * state); a column with more than one state (e.g. Approved/Rejected, both
 * reachable only from Pending Approval) renders them stacked as alternatives,
 * not as if one comes before the other.
 *
 * "Done" is walked from real Approval history, not guessed via shortest
 * path — a shortest-path guess is wrong whenever the real route was the
 * longer branch (e.g. a $150k contract that genuinely went through CFO
 * Approval would still have a *shorter* Legal Review -> Active edge sitting
 * right there, and a shortest-path guess would confidently mark CFO
 * Approval as never happened). Every approval-gated hop's real outcome is
 * looked up from the instance's own Approval rows (already fetched by the
 * caller); only genuinely-automatic single-target hops are inferred.
 *
 * Falls back to the previous flat "creation order" rendering if there's no
 * is_initial state or no transitions to build a graph from — same
 * good-enough-at-a-glance bar the original version set, just correct once
 * branch data is actually available.
 */
export function StateStepper({
  states,
  transitions,
  approvals,
  currentState,
}: {
  states: StateDefinition[];
  transitions: TransitionRule[];
  approvals: Approval[];
  currentState: string;
}) {
  const initial = states.find((s) => s.is_initial);
  const rejectionState = states.find((s) => s.is_rejection_state);
  const validNames = new Set(states.map((s) => s.name));

  const graph: Record<string, string[]> = {};
  for (const t of transitions) {
    if (!validNames.has(t.from_state) || !validNames.has(t.to_state)) continue;
    (graph[t.from_state] ??= []).push(t.to_state);
    // /reject isn't its own TransitionRule row — any approval-gated
    // transition can instead be rejected to the Application's single
    // designated is_rejection_state (see app/api/applications.py's
    // reject_application_instance_transition). Without this implicit edge,
    // the rejection state looks unreachable from here and gets stranded in
    // its own trailing column instead of alongside its real alternative.
    if (t.requires_approval && rejectionState && rejectionState.name !== t.from_state) {
      (graph[t.from_state] ??= []).push(rejectionState.name);
    }
  }

  const columns = initial ? rankColumns(states, graph, initial.name) : null;
  const doneNames = initial
    ? realDonePath(initial.name, currentState, transitions, approvals, rejectionState?.name, validNames)
    : new Set<string>();

  if (!columns) {
    // Fallback: no is_initial configured, can't build a graph — flat order.
    return (
      <div className="flex items-center w-full">
        {states.map((s, i) => (
          <StepNode
            key={s.id}
            name={s.name}
            index={i + 1}
            status={s.name === currentState ? "current" : doneNames.has(s.name) ? "done" : "upcoming"}
            connectorAfter={i < states.length - 1}
          />
        ))}
      </div>
    );
  }

  return (
    <div className="flex items-stretch w-full">
      {columns.map((column, colIndex) => (
        <div key={colIndex} className="flex items-center flex-1 last:flex-none">
          <div className="flex flex-col gap-3 shrink-0">
            {column.map((s) => (
              <StepNode
                key={s.id}
                name={s.name}
                index={colIndex + 1}
                status={s.name === currentState ? "current" : doneNames.has(s.name) ? "done" : "upcoming"}
                connectorAfter={false}
                branchLabel={column.length > 1 ? "or" : undefined}
              />
            ))}
          </div>
          {colIndex < columns.length - 1 && (
            <div
              className={`h-px flex-1 mx-2 mb-4 ${
                columns[colIndex + 1].some((s) => doneNames.has(s.name) || s.name === currentState)
                  ? "bg-indigo-200"
                  : "bg-slate-200"
              }`}
            />
          )}
        </div>
      ))}
    </div>
  );
}

function StepNode({
  name,
  index,
  status,
  connectorAfter,
  branchLabel,
}: {
  name: string;
  index: number | undefined;
  status: "done" | "current" | "upcoming";
  connectorAfter: boolean;
  branchLabel?: string;
}) {
  return (
    <div className="flex items-center">
      {branchLabel && (
        <span className="text-[10px] uppercase tracking-wide text-slate-300 mr-1.5 w-4 text-center shrink-0">
          {branchLabel}
        </span>
      )}
      <div className="flex flex-col items-center gap-1.5 shrink-0">
        <div
          className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-medium shrink-0 ${
            status === "current"
              ? "bg-indigo-600 text-white ring-4 ring-indigo-100"
              : status === "done"
                ? "bg-indigo-100 text-indigo-700"
                : "bg-slate-100 text-slate-400"
          }`}
        >
          {status === "done" ? <Check size={13} strokeWidth={2.5} /> : index}
        </div>
        <span
          className={`text-xs whitespace-nowrap ${
            status === "current" ? "font-medium text-slate-900" : status === "upcoming" ? "text-slate-400" : "text-slate-600"
          }`}
        >
          {name}
        </span>
      </div>
      {connectorAfter && <div className="h-px flex-1 mx-2 mb-4 bg-slate-200" />}
    </div>
  );
}

/** Shortest-path BFS rank (distance from `initial`) for every state reachable from it. */
function rankOf(initial: string, graph: Record<string, string[]>): Map<string, number> {
  const ranks = new Map<string, number>([[initial, 0]]);
  const queue = [initial];
  while (queue.length) {
    const cur = queue.shift()!;
    const rank = ranks.get(cur)!;
    for (const next of graph[cur] ?? []) {
      if (!ranks.has(next)) {
        ranks.set(next, rank + 1);
        queue.push(next);
      }
    }
  }
  return ranks;
}

/** Groups every state into rank-ordered columns; states unreachable from initial trail at the end, each in their own column. */
function rankColumns(
  states: StateDefinition[],
  graph: Record<string, string[]>,
  initialName: string
): StateDefinition[][] {
  const ranks = rankOf(initialName, graph);
  const maxRank = Math.max(0, ...Array.from(ranks.values()));
  const byRank = new Map<number, StateDefinition[]>();
  const unreached: StateDefinition[] = [];

  for (const s of states) {
    const r = ranks.get(s.name);
    if (r === undefined) {
      unreached.push(s);
      continue;
    }
    if (!byRank.has(r)) byRank.set(r, []);
    byRank.get(r)!.push(s);
  }

  const columns: StateDefinition[][] = [];
  for (let r = 0; r <= maxRank; r++) {
    if (byRank.has(r)) columns.push(byRank.get(r)!);
  }
  for (const s of unreached) columns.push([s]);
  return columns;
}

/**
 * Walks the real route from `from` toward `to`, one hop at a time, and
 * returns every state genuinely confirmed passed through (never including
 * `to` itself). A state with exactly one outgoing, non-approval-gated
 * transition is taken automatically (unambiguous, matches
 * auto_advance_instance's own behavior); anything else (approval-gated, or
 * genuinely multiple options) is resolved by finding the instance's real
 * Approval row for one of that state's outgoing TransitionRules — a
 * "rejected" decision goes to rejectionStateName instead of the rule's own
 * to_state, same as the real /reject endpoint. Stops the moment no real hop
 * can be determined (e.g. the next approval hasn't happened yet) rather
 * than guessing further — under-marking "done" is safe, over-marking isn't.
 */
function realDonePath(
  from: string,
  to: string,
  transitions: TransitionRule[],
  approvals: Approval[],
  rejectionStateName: string | undefined,
  validNames: Set<string>
): Set<string> {
  const done = new Set<string>();
  const seen = new Set([from]);
  let cur = from;

  while (cur !== to) {
    done.add(cur);
    const outgoing = transitions.filter((t) => t.from_state === cur && validNames.has(t.to_state));

    let next: string | null = null;
    if (outgoing.length === 1 && !outgoing[0].requires_approval) {
      next = outgoing[0].to_state;
    } else if (outgoing.length > 0) {
      const approval = approvals.find((a) => outgoing.some((t) => t.id === a.transition_rule_id));
      if (approval) {
        next =
          approval.decision === "rejected" && rejectionStateName
            ? rejectionStateName
            : (outgoing.find((t) => t.id === approval.transition_rule_id)?.to_state ?? null);
      }
    }

    if (next === null || seen.has(next)) break;
    seen.add(next);
    cur = next;
  }

  return done;
}
