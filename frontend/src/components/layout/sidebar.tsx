"use client";

/**
 * Collapsible left navigation: Monitoring (Overview, BI Dashboards) and
 * Intelligence (Root Cause AI, Ask the Network, Knowledge Base) sections.
 *
 * Where this sits in the flow: src/components/layout/app-shell.tsx -> [this
 * component], active-route highlighting driven by `usePathname()`.
 */

import {
  Activity,
  BarChart3,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  LayoutDashboard,
  MessageCircle,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { Logo, LogoMark } from "@/components/brand/logo-mark";
import { cn } from "@/lib/utils";

interface NavItem {
  href: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

interface NavSection {
  title: string;
  items: NavItem[];
}

const SECTIONS: NavSection[] = [
  {
    title: "Monitoring",
    items: [
      { href: "/", label: "Overview", icon: LayoutDashboard },
      { href: "/bi", label: "BI Dashboards", icon: BarChart3 },
    ],
  },
  {
    title: "Intelligence",
    items: [
      { href: "/rca", label: "Root Cause AI", icon: Activity },
      { href: "/ask", label: "Ask the Network", icon: MessageCircle },
      { href: "/kb", label: "Knowledge Base", icon: BookOpen },
    ],
  },
];

export function Sidebar() {
  const [collapsed, setCollapsed] = useState(false);
  const pathname = usePathname();

  return (
    <aside
      className={cn(
        "flex h-full flex-col border-r border-border bg-sidebar text-sidebar-foreground transition-[width] duration-200",
        collapsed ? "w-14" : "w-56",
      )}
    >
      <div
        className={cn(
          "flex px-3 py-3",
          collapsed ? "flex-col items-center gap-2" : "items-center justify-between",
        )}
      >
        {collapsed ? <LogoMark className="size-5 shrink-0 text-primary" /> : <Logo />}
        <button
          type="button"
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          onClick={() => setCollapsed((c) => !c)}
          className="flex size-6 items-center justify-center rounded-md text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
        >
          {collapsed ? <ChevronRight className="size-4" /> : <ChevronLeft className="size-4" />}
        </button>
      </div>

      <nav className="flex flex-1 flex-col gap-4 overflow-y-auto px-2 py-2">
        {SECTIONS.map((section) => (
          <div key={section.title} className="flex flex-col gap-1">
            {!collapsed && (
              <span className="px-2 text-[0.65rem] font-semibold tracking-wider text-muted-foreground uppercase">
                {section.title}
              </span>
            )}
            {section.items.map((item) => {
              const isActive = pathname === item.href;
              const Icon = item.icon;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  title={collapsed ? item.label : undefined}
                  className={cn(
                    "flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm font-medium transition-colors",
                    isActive
                      ? "bg-sidebar-primary text-sidebar-primary-foreground"
                      : "text-sidebar-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground",
                  )}
                >
                  <Icon className="size-4 shrink-0" />
                  {!collapsed && <span className="truncate">{item.label}</span>}
                </Link>
              );
            })}
          </div>
        ))}
      </nav>
    </aside>
  );
}
