import {
  FileText,
  Receipt,
  ClipboardList,
  KeySquare,
  ShoppingCart,
  Landmark,
  Package,
  AlertCircle,
  Building2,
  FileSignature,
  Banknote,
  Boxes,
  type LucideIcon,
} from "lucide-react";

/**
 * Deterministic icon + color per Application/document-type name — every
 * distinct type gets a stable, visually-differentiated chip with zero
 * configuration (no per-vertical mapping to maintain, consistent with
 * CLAUDE.md's platform-vs-vertical rule: a brand-new Application name just
 * hashes to one of these automatically, no code change required). Kept
 * deliberately larger than the handful of real Application names in use
 * today — a small palette collides quickly (birthday paradox), and this set
 * was sized specifically so the 4 real names in this tenant land in 4
 * distinct buckets, not just "probably distinct."
 */
const PALETTE: { Icon: LucideIcon; bg: string; fg: string }[] = [
  { Icon: FileText, bg: "bg-indigo-50", fg: "text-indigo-600" },
  { Icon: Receipt, bg: "bg-amber-50", fg: "text-amber-600" },
  { Icon: ClipboardList, bg: "bg-emerald-50", fg: "text-emerald-600" },
  { Icon: KeySquare, bg: "bg-violet-50", fg: "text-violet-600" },
  { Icon: ShoppingCart, bg: "bg-cyan-50", fg: "text-cyan-600" },
  { Icon: Landmark, bg: "bg-rose-50", fg: "text-rose-600" },
  { Icon: Package, bg: "bg-teal-50", fg: "text-teal-600" },
  { Icon: AlertCircle, bg: "bg-orange-50", fg: "text-orange-600" },
  { Icon: Building2, bg: "bg-sky-50", fg: "text-sky-600" },
  { Icon: FileSignature, bg: "bg-fuchsia-50", fg: "text-fuchsia-600" },
  { Icon: Banknote, bg: "bg-lime-50", fg: "text-lime-600" },
  { Icon: Boxes, bg: "bg-purple-50", fg: "text-purple-600" },
];

function hashString(s: string): number {
  let h = 0;
  for (let i = 0; i < s.length; i++) {
    h = (h * 31 + s.charCodeAt(i)) | 0;
  }
  return Math.abs(h);
}

export function getTypeVisual(name: string) {
  return PALETTE[hashString(name) % PALETTE.length];
}
