"use client";

import { useState, type FormEvent } from "react";
import useSWR from "swr";
import { Plus, UserRound, KeyRound } from "lucide-react";
import { RequireAuth } from "@/components/RequireAuth";
import { useAuth } from "@/lib/auth";
import { api, fetcher, ApiError, type UserRecord, type RoleRecord } from "@/lib/api";
import { PageHeader, Card, SectionTitle, Badge, EmptyState, Button, Input, Select } from "@/components/ui";

function UserRow({
  user,
  roles,
  isAdmin,
  onRoleChanged,
}: {
  user: UserRecord;
  roles: RoleRecord[];
  isAdmin: boolean;
  onRoleChanged: () => void;
}) {
  const [role, setRole] = useState(user.role);
  const [savingRole, setSavingRole] = useState(false);
  const [roleError, setRoleError] = useState<string | null>(null);

  const [resettingPassword, setResettingPassword] = useState(false);
  const [newPassword, setNewPassword] = useState("");
  const [savingPassword, setSavingPassword] = useState(false);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [passwordSaved, setPasswordSaved] = useState(false);

  async function handleSaveRole() {
    setRoleError(null);
    setSavingRole(true);
    try {
      await api.updateUserRole(user.id, role);
      onRoleChanged();
    } catch (err) {
      setRoleError(err instanceof ApiError ? err.message : "Failed to update role");
    } finally {
      setSavingRole(false);
    }
  }

  async function handleSavePassword() {
    setPasswordError(null);
    setPasswordSaved(false);
    setSavingPassword(true);
    try {
      await api.updateUserPassword(user.id, newPassword);
      setNewPassword("");
      setResettingPassword(false);
      setPasswordSaved(true);
    } catch (err) {
      setPasswordError(err instanceof ApiError ? err.message : "Failed to update password");
    } finally {
      setSavingPassword(false);
    }
  }

  return (
    <div className="flex flex-col gap-1.5 px-3 py-2.5 rounded-lg hover:bg-slate-50">
      <div className="flex items-center gap-3">
        <div className="w-8 h-8 rounded-lg bg-indigo-50 flex items-center justify-center shrink-0">
          <UserRound size={14} className="text-indigo-600" />
        </div>
        <div className="flex-1 min-w-0">
          <p className="text-sm font-medium text-slate-900 truncate">{user.email}</p>
          <p className="text-xs text-slate-400 font-mono">
            {user.source === "manual" ? "Manual" : user.source}
            {passwordSaved && <span className="text-emerald-600 ml-2">password updated</span>}
          </p>
        </div>
        {isAdmin ? (
          <div className="flex items-center gap-2 shrink-0">
            <Select value={role} onChange={(e) => setRole(e.target.value)} className="text-xs">
              {roles.map((r) => (
                <option key={r.id} value={r.name}>
                  {r.name}
                </option>
              ))}
            </Select>
            <Button
              variant="secondary"
              onClick={handleSaveRole}
              disabled={savingRole || role === user.role}
            >
              Save
            </Button>
            <button
              onClick={() => setResettingPassword((v) => !v)}
              className="text-slate-400 hover:text-indigo-600 p-1.5"
              title="Reset password"
            >
              <KeyRound size={14} />
            </button>
          </div>
        ) : (
          <Badge tone="neutral">{user.role}</Badge>
        )}
      </div>
      {roleError && <p className="text-xs text-red-600 pl-11">{roleError}</p>}
      {resettingPassword && (
        <div className="flex items-center gap-2 pl-11">
          <Input
            type="password"
            placeholder="New password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            className="text-xs flex-1 max-w-56"
            autoComplete="off"
          />
          <Button
            variant="secondary"
            onClick={handleSavePassword}
            disabled={savingPassword || !newPassword}
          >
            Set password
          </Button>
          {passwordError && <p className="text-xs text-red-600">{passwordError}</p>}
        </div>
      )}
    </div>
  );
}

function UsersAdmin() {
  const { user: currentUser } = useAuth();
  const isAdmin = currentUser?.role === "Admin";

  const { data: users, mutate: mutateUsers } = useSWR<UserRecord[]>("/users", fetcher);
  const { data: roles } = useSWR<RoleRecord[]>("/roles", fetcher);

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [newUserRole, setNewUserRole] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await api.createUser({ email, password, role: newUserRole });
      setEmail("");
      setPassword("");
      setNewUserRole("");
      mutateUsers();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create user");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="max-w-2xl">
      <PageHeader
        title="Users"
        description="Team members and their roles — resolved manually today, from a connected directory later."
      />

      <Card className="mb-6">
        <SectionTitle>Users ({users?.length ?? 0})</SectionTitle>
        <div className="flex flex-col gap-1">
          {users?.map((u) => (
            <UserRow
              key={u.id}
              user={u}
              roles={roles ?? []}
              isAdmin={isAdmin}
              onRoleChanged={mutateUsers}
            />
          ))}
          {users?.length === 0 && <EmptyState>No users yet.</EmptyState>}
        </div>
      </Card>

      {isAdmin && (
        <Card>
          <SectionTitle>Add a user</SectionTitle>
          <form onSubmit={handleSubmit} className="flex flex-col gap-3">
            <div className="flex gap-2">
              <Input
                type="email"
                placeholder="Email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="flex-1"
                required
              />
              <Input
                type="password"
                placeholder="Temporary password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="flex-1"
                autoComplete="off"
                required
              />
              <Select
                value={newUserRole}
                onChange={(e) => setNewUserRole(e.target.value)}
                className="w-40"
                required
              >
                <option value="">role…</option>
                {roles?.map((r) => (
                  <option key={r.id} value={r.name}>
                    {r.name}
                  </option>
                ))}
              </Select>
              <Button type="submit" disabled={submitting}>
                <Plus size={14} strokeWidth={2.5} />
                Add
              </Button>
            </div>
            {error && <p className="text-sm text-red-600">{error}</p>}
          </form>
        </Card>
      )}
    </div>
  );
}

export default function UsersPage() {
  return (
    <RequireAuth>
      <UsersAdmin />
    </RequireAuth>
  );
}
