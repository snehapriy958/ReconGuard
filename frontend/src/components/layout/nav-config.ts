import { LayoutDashboard, UploadCloud, ClipboardCheck, AlertTriangle, BarChart3, type LucideIcon } from "lucide-react";

export interface NavItem {
  name: string;
  href: string;
  icon: LucideIcon;
  description: string;
}

export const NAV_ITEMS: NavItem[] = [
  { name: "Overview", href: "/", icon: LayoutDashboard, description: "Workspace and batch history" },
  { name: "Reconcile", href: "/upload", icon: UploadCloud, description: "Submit records and inspect batch results" },
  { name: "Review Queue", href: "/reviews", icon: ClipboardCheck, description: "Review cases requiring human action" },
  { name: "Exceptions", href: "/exceptions", icon: AlertTriangle, description: "Investigate unresolved records" },
  { name: "Analytics", href: "/portfolio", icon: BarChart3, description: "Portfolio and model evaluation" },
];

export function isNavItemActive(href: string, pathname: string): boolean {
  if (href === "/") return pathname === "/";
  if (href === "/upload") return pathname === "/upload" || pathname.startsWith("/batches/") ||
    pathname.startsWith("/decisions/");
  if (href === "/portfolio") return pathname === "/portfolio" || pathname === "/model-evaluation";
  if (href === "/batches") return pathname === "/batches" || pathname.startsWith("/batches/") ||
    pathname.startsWith("/decisions/");
  return pathname === href || pathname.startsWith(`${href}/`);
}
