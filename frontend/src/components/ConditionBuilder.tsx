"use client";

import { useState } from "react";
import { Plus, X } from "lucide-react";
import type { FieldDefinition } from "@/lib/api";
import { Select, Input } from "@/components/ui";

type Operator = ">" | "<" | ">=" | "<=" | "==" | "!=";
const OPERATORS: Operator[] = [">", "<", ">=", "<=", "==", "!="];

interface Clause {
  field: string;
  op: Operator;
  value: string;
}

const EMPTY_CLAUSE: Clause = { field: "", op: ">", value: "" };

function quoteIfNeeded(value: string, fieldType: string | undefined): string {
  if (fieldType === "number") return value;
  return /\s/.test(value) ? `'${value}'` : value;
}

function serialize(clauses: Clause[], joiner: "AND" | "OR", fields: FieldDefinition[]): string {
  const complete = clauses.filter((c) => c.field && c.value);
  return complete
    .map((c) => {
      const fieldType = fields.find((f) => f.field_name === c.field)?.field_type;
      return `${c.field} ${c.op} ${quoteIfNeeded(c.value, fieldType)}`;
    })
    .join(` ${joiner} `);
}

/**
 * Structured builder for TransitionRule.condition_expr — a list of
 * (field, operator, value) clauses joined uniformly by AND or OR (no
 * mixing, no parentheses — matches the backend's flat-clause parser in
 * app/services/transitions.py). Serializes to the same string format the
 * backend already expects, so no API shape change was needed.
 */
export function ConditionBuilder({
  fields,
  onChange,
}: {
  fields: FieldDefinition[];
  onChange: (expr: string) => void;
}) {
  const [clauses, setClauses] = useState<Clause[]>([{ ...EMPTY_CLAUSE }]);
  const [joiner, setJoiner] = useState<"AND" | "OR">("AND");

  function updateClause(index: number, patch: Partial<Clause>) {
    const next = clauses.map((c, i) => (i === index ? { ...c, ...patch } : c));
    setClauses(next);
    onChange(serialize(next, joiner, fields));
  }

  function addClause() {
    const next = [...clauses, { ...EMPTY_CLAUSE }];
    setClauses(next);
    onChange(serialize(next, joiner, fields));
  }

  function removeClause(index: number) {
    const next = clauses.filter((_, i) => i !== index);
    setClauses(next);
    onChange(serialize(next, joiner, fields));
  }

  function updateJoiner(newJoiner: "AND" | "OR") {
    setJoiner(newJoiner);
    onChange(serialize(clauses, newJoiner, fields));
  }

  return (
    <div className="flex flex-col gap-2">
      {clauses.map((clause, i) => {
        const selectedField = fields.find((f) => f.field_name === clause.field);
        const isNumber = selectedField?.field_type === "number";
        return (
          <div key={i} className="flex items-center gap-2">
            {i === 0 ? (
              <span className="w-14 shrink-0 text-xs text-slate-400 text-center">if</span>
            ) : (
              <Select
                value={joiner}
                onChange={(e) => updateJoiner(e.target.value as "AND" | "OR")}
                className="w-14 shrink-0 text-xs"
              >
                <option value="AND">AND</option>
                <option value="OR">OR</option>
              </Select>
            )}
            <Select
              value={clause.field}
              onChange={(e) => updateClause(i, { field: e.target.value })}
              className="flex-1 text-xs"
            >
              <option value="">field…</option>
              {fields.map((f) => (
                <option key={f.id} value={f.field_name}>
                  {f.field_name} ({f.field_type})
                </option>
              ))}
            </Select>
            <Select
              value={clause.op}
              onChange={(e) => updateClause(i, { op: e.target.value as Operator })}
              className="w-20 shrink-0 text-xs font-mono"
            >
              {OPERATORS.map((o) => (
                <option key={o} value={o}>
                  {o}
                </option>
              ))}
            </Select>
            <Input
              type={isNumber ? "number" : "text"}
              placeholder={isNumber ? "50000" : "value"}
              value={clause.value}
              onChange={(e) => updateClause(i, { value: e.target.value })}
              className="flex-1 text-xs"
            />
            {clauses.length > 1 && (
              <button
                type="button"
                onClick={() => removeClause(i)}
                className="shrink-0 text-slate-400 hover:text-red-600"
                title="Remove condition"
              >
                <X size={13} />
              </button>
            )}
          </div>
        );
      })}
      <button
        type="button"
        onClick={addClause}
        className="inline-flex items-center gap-1 text-xs text-indigo-600 hover:text-indigo-800 self-start"
      >
        <Plus size={12} strokeWidth={2.5} />
        Add condition
      </button>
    </div>
  );
}
