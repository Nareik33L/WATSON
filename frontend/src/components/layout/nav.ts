export interface NavItem {
  to: string;
  label: string;
  icon: string;
  end?: boolean;
}

export const NAV: { section: string; items: NavItem[] }[] = [
  {
    section: "Cockpit",
    items: [
      { to: "/", label: "Today", icon: "today", end: true },
      { to: "/activity", label: "Activity", icon: "activity" },
      { to: "/deals", label: "Opportunities", icon: "opportunities" },
      { to: "/customers", label: "Customers", icon: "customers" },
      { to: "/insights", label: "Insights", icon: "insights" },
      { to: "/approvals", label: "CRM updates", icon: "crm" },
    ],
  },
  {
    section: "System",
    items: [
      { to: "/status", label: "System status", icon: "status" },
      { to: "/settings", label: "Settings", icon: "settings" },
    ],
  },
  {
    section: "Helios demo fixture",
    items: [
      { to: "/briefing", label: "Daily Briefing", icon: "briefing" },
      { to: "/commitments", label: "Commitments", icon: "commitments" },
      { to: "/forecast", label: "Forecast", icon: "forecast" },
      { to: "/files", label: "Files & Reports", icon: "files" },
      { to: "/integrations", label: "Integrations", icon: "integrations" },
    ],
  },
];

export const SYNTHETIC_NAV: { section: string; items: NavItem[] }[] = [
  {
    section: "Sales OS",
    items: [
      { to: "/", label: "Today", icon: "today", end: true },
      { to: "/synthetic/activity", label: "Activity", icon: "activity" },
      { to: "/synthetic/opportunities", label: "Opportunities", icon: "opportunities" },
      { to: "/synthetic/customers", label: "Customers", icon: "customers" },
      { to: "/synthetic/insights", label: "Insights", icon: "insights" },
      { to: "/synthetic/crm-updates", label: "CRM updates", icon: "crm" },
    ],
  },
  {
    section: "Synthetic system",
    items: [
      { to: "/synthetic/status", label: "System status", icon: "status" },
      { to: "/synthetic/timeline", label: "Timeline", icon: "timeline" },
    ],
  },
];

export const LIVE_NAV: { section: string; items: NavItem[] }[] = [
  {
    section: "Live",
    items: [{ to: "/live", label: "Live environment", icon: "status", end: true }],
  },
];

export const REAL_NAV: { section: string; items: NavItem[] }[] = [
  {
    section: "Real feed",
    items: [
      { to: "/real", label: "Today", icon: "today", end: true },
      { to: "/real/email", label: "Email folder", icon: "files" },
    ],
  },
];

export type EnvironmentId = "helios" | "synthetic" | "live" | "real";

export function environmentFromPath(pathname: string): EnvironmentId {
  if (pathname === "/real" || pathname.startsWith("/real/")) return "real";
  if (pathname === "/live" || pathname.startsWith("/live/")) return "live";
  if (
    pathname === "/" ||
    pathname === "/synthetic" ||
    pathname.startsWith("/synthetic/") ||
    pathname === "/synthetic-timeline"
  ) {
    return "synthetic";
  }
  return "helios";
}
