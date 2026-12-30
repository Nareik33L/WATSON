import {
  Activity,
  Briefcase,
  Building2,
  LineChart,
  FolderOpen,
  Inbox,
  LayoutDashboard,
  Lightbulb,
  ListChecks,
  Plug,
  Settings,
  Shield,
  SunMedium,
  Timer,
  type LucideIcon,
} from "lucide-react";
import { NavLink, useLocation } from "react-router-dom";
import { LIVE_NAV, NAV, REAL_NAV, SYNTHETIC_NAV, environmentFromPath } from "@/components/layout/nav";
import { cn } from "@/lib/utils";

const ICONS: Record<string, LucideIcon> = {
  today: LayoutDashboard,
  overview: LayoutDashboard,
  briefing: SunMedium,
  opportunities: Briefcase,
  deals: Briefcase,
  customers: Building2,
  insights: Lightbulb,
  crm: Inbox,
  commitments: ListChecks,
  approvals: Inbox,
  forecast: LineChart,
  files: FolderOpen,
  activity: Activity,
  status: Shield,
  integrations: Plug,
  settings: Settings,
  timeline: Timer,
};

const SUBTITLES = {
  helios: "Helios Demo",
  synthetic: "Sales OS",
  live: "Live · gated",
  real: "Real feed · not connected",
};

export function Sidebar({
  pending,
  onNavigate,
  className,
}: {
  pending: number;
  onNavigate?: () => void;
  className?: string;
}) {
  const location = useLocation();
  const environment = environmentFromPath(location.pathname);
  const groups = environment === "synthetic" ? SYNTHETIC_NAV : environment === "real" ? REAL_NAV : environment === "live" ? LIVE_NAV : NAV;
  return (
    <aside className={cn("flex h-full w-64 flex-col bg-navy-950 text-[#d5deea]", className)}>
      <div className="flex items-center gap-3 px-5 py-6">
        <div className="grid h-10 w-10 place-items-center rounded-xl bg-white/10 text-sm font-semibold text-white ring-1 ring-white/15">
          CC
        </div>
        <div>
          <div className="text-[15px] font-semibold tracking-tight text-white">Command Centre</div>
          <div className="mt-0.5 text-xs text-[#9fb4cc]" data-testid="environment-subtitle">{SUBTITLES[environment]}</div>
        </div>
      </div>
      <nav className="flex-1 space-y-6 overflow-y-auto px-3 pb-4" aria-label="Primary">
        {groups.map((group) => (
          <div key={group.section}>
            <div className="px-3 pb-2 text-[11px] font-medium uppercase tracking-wider text-[#8aa0b8]">{group.section}</div>
            <ul className="space-y-1">
              {group.items.map((item) => {
                const Icon = ICONS[item.icon] ?? LayoutDashboard;
                return (
                  <li key={item.to}>
                    <NavLink
                      to={item.to}
                      end={item.end}
                      data-testid={`nav-${item.icon}`}
                      onClick={onNavigate}
                      className={({ isActive }) =>
                        cn(
                          "flex items-center gap-2.5 rounded-lg px-3 py-2.5 text-sm text-[#e6edf6]",
                          "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#8eb4ea]",
                          isActive ? "bg-white/10 font-medium text-white shadow-[inset_3px_0_0_#8eb4ea]" : "hover:bg-white/5",
                        )
                      }
                    >
                      <Icon className="h-4 w-4 shrink-0 text-[#b7c6d9]" aria-hidden="true" />
                      <span className="flex-1">{item.label}</span>
                      {environment === "helios" && item.icon === "crm" && pending > 0 ? (
                        <span className="rounded-full bg-white/15 px-1.5 text-[11px] tabular-nums text-white">{pending}</span>
                      ) : null}
                    </NavLink>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>
      <div className="border-t border-white/10 px-5 py-4 text-xs text-[#9fb4cc]">Local only</div>
    </aside>
  );
}
