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
    section: "Synthetic demonstration",
    items: [{ to: "/synthetic-timeline", label: "Synthetic timeline", icon: "timeline" }],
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
