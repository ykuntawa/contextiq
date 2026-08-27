"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { LogOut } from "lucide-react";
import { useAuth } from "@/lib/auth";

const MODES = [
  { href: "/workspace/instances", label: "Workspace" },
  { href: "/admin/applications", label: "Admin" },
];

export function TopNav() {
  const { user, logout } = useAuth();
  const pathname = usePathname();

  if (!user) return null;

  return (
    <header className="h-14 border-b border-slate-200/80 bg-white flex items-center px-5 gap-6 shrink-0">
      <Link href="/workspace/instances" className="flex items-center gap-2">
        <div className="w-6 h-6 rounded-md bg-indigo-600 flex items-center justify-center">
          <span className="text-white text-[10px] font-bold">C</span>
        </div>
        <span className="font-semibold text-slate-900 text-sm">ContextIQ</span>
      </Link>

      <nav className="flex items-center gap-1">
        {MODES.map(({ href, label }) => {
          const active = pathname.startsWith(`/${label.toLowerCase()}`);
          return (
            <Link
              key={href}
              href={href}
              className={`px-3 py-1.5 rounded-lg text-sm font-medium transition-colors ${
                active ? "bg-indigo-50 text-indigo-700" : "text-slate-500 hover:text-slate-900"
              }`}
            >
              {label}
            </Link>
          );
        })}
      </nav>

      <div className="ml-auto flex items-center gap-3 text-sm text-slate-600">
        <span>
          {user.email} <span className="text-slate-400">({user.role})</span>
        </span>
        <button
          onClick={logout}
          className="flex items-center gap-1.5 text-slate-400 hover:text-slate-900 cursor-pointer"
        >
          <LogOut size={14} strokeWidth={2} />
        </button>
      </div>
    </header>
  );
}
