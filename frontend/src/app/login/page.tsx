"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { ApiError } from "@/lib/api";
import { Card, Button, Input } from "@/components/ui";

export default function LoginPage() {
  const { user, login } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("ap-manager@acme.com");
  const [password, setPassword] = useState("password123");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // An already-authenticated user landing on /login (a stale tab, a bookmark,
  // navigating back) should never see the sign-in form again — send them
  // straight into the app instead of showing both at once.
  useEffect(() => {
    if (user) router.replace("/workspace/instances");
  }, [user, router]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email, password);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Login failed");
    } finally {
      setSubmitting(false);
    }
  }

  if (user) return null;

  return (
    <div className="min-h-[80vh] flex items-center justify-center relative overflow-hidden">
      <div
        aria-hidden
        className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[36rem] h-[36rem] rounded-full bg-indigo-400/10 blur-3xl pointer-events-none"
      />
      <div className="w-full max-w-sm relative">
        <div className="flex flex-col items-center mb-6">
          <div className="w-11 h-11 rounded-xl bg-indigo-600 shadow-sm shadow-indigo-600/30 flex items-center justify-center mb-3.5">
            <span className="text-white text-base font-bold">C</span>
          </div>
          <h1 className="text-xl font-semibold text-slate-900 tracking-tight">ContextIQ</h1>
          <p className="text-sm text-slate-500 mt-1">Sign in to continue</p>
        </div>

        <Card>
          <form onSubmit={handleSubmit} className="flex flex-col gap-3.5">
            <label className="flex flex-col gap-1.5 text-sm text-slate-700">
              Email
              <Input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </label>
            <label className="flex flex-col gap-1.5 text-sm text-slate-700">
              Password
              <Input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </label>
            {error && <p className="text-sm text-red-600">{error}</p>}
            <Button type="submit" disabled={submitting} className="w-full justify-center mt-1">
              {submitting ? "Logging in…" : "Log in"}
            </Button>
          </form>
        </Card>
      </div>
    </div>
  );
}
