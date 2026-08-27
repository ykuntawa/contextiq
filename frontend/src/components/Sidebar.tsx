"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import useSWR from "swr";
import {
  LayoutGrid,
  Sparkles,
  Inbox,
  Users,
  ShieldCheck,
  Share2,
  Plug,
  Lightbulb,
  ClipboardCheck,
  Timer,
  MessageCircleQuestion,
  BookOpen,
} from "lucide-react";
import { useAuth } from "@/lib/auth";
import { api, type PendingApproval } from "@/lib/api";

const ADMIN_SECTIONS = [
  {
    label: "Configuration",
    items: [
      { href: "/admin/applications", label: "Applications", icon: LayoutGrid },
      { href: "/admin/connectors", label: "Connectors", icon: Plug },
      { href: "/admin/context-objects", label: "Context Objects", icon: Share2 },
    ],
  },
  {
    label: "Management",
    items: [
      { href: "/admin/users", label: "Users", icon: Users },
      { href: "/admin/roles", label: "Roles", icon: ShieldCheck },
      { href: "/admin/settings/llm", label: "Settings", icon: Sparkles },
      { href: "/admin/settings/reasoning-job", label: "Reasoning Job", icon: Timer },
    ],
  },
];

const WORKSPACE_SECTIONS = [
  {
    label: "Workspace",
    items: [
      { href: "/workspace/instances", label: "Instances", icon: Inbox },
      { href: "/workspace/approvals", label: "Approvals", icon: ClipboardCheck },
      { href: "/workspace/insights", label: "Insights", icon: Lightbulb },
      { href: "/workspace/ask", label: "Ask", icon: MessageCircleQuestion },
      { href: "/workspace/knowledge-sources", label: "Knowledge Sources", icon: BookOpen },
    ],
  },
];

function NavLink({
  href,
  label,
  icon: Icon,
  active,
  count,
}: {
  href: string;
  label: string;
  icon: typeof Inbox;
  active: boolean;
  count?: number;
}) {
  return (
    <Link
      href={href}
      className={`flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm transition-colors ${
        active
          ? "bg-indigo-50 text-indigo-700 font-medium"
          : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
      }`}
    >
      <Icon size={16} strokeWidth={2} />
      <span className="flex-1">{label}</span>
      {!!count && (
        <span
          className={`text-[11px] font-semibold rounded-full min-w-[18px] h-[18px] px-1 flex items-center justify-center tabular-nums ${
            active ? "bg-indigo-600 text-white" : "bg-slate-200 text-slate-600"
          }`}
        >
          {count}
        </span>
      )}
    </Link>
  );
}

export function Sidebar() {
  const { user } = useAuth();
  const pathname = usePathname();
  // Only relevant in Workspace, but cheap enough to always fetch once
  // logged in — a real, data-driven nav badge, not decoration.
  const { data: pendingApprovals } = useSWR<PendingApproval[]>(
    user ? "/approvals/pending" : null,
    () => api.listPendingApprovals()
  );

  if (!user) return null;

  const sections = pathname.startsWith("/admin") ? ADMIN_SECTIONS : WORKSPACE_SECTIONS;

  return (
    <aside className="w-56 shrink-0 min-h-[calc(100vh-3.5rem)] bg-white border-r border-slate-200/80 px-3 py-5">
      {sections.map((section) => (
        <div key={section.label} className="mb-5 last:mb-0">
          <p className="px-3 mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
            {section.label}
          </p>
          <nav className="flex flex-col gap-0.5">
            {section.items.map(({ href, label, icon }) => {
              const active = pathname === href || pathname.startsWith(`${href}/`);
              const count = href === "/workspace/approvals" ? pendingApprovals?.length : undefined;
              return <NavLink key={href} href={href} label={label} icon={icon} active={active} count={count} />;
            })}
          </nav>
        </div>
      ))}
    </aside>
  );
}
