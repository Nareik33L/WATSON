import { Menu } from "lucide-react";
import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { Sidebar } from "@/components/layout/Sidebar";
import { environmentFromPath } from "@/components/layout/nav";
import { useApi } from "@/lib/useApi";
import type { Meta } from "@/lib/types";

interface WorkspaceValue {
  meta: Meta | null;
  reloadMeta: () => void;
}

interface SyntheticMeta {
  loaded: boolean;
  current_date: string;
  workbook_version: string;
  workbook_label: string;
  disclaimer: string;
}

const WorkspaceContext = createContext<WorkspaceValue | null>(null);

export function useWorkspace(): WorkspaceValue {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("Workspace is only available inside the app shell.");
  return value;
}

const TITLES: [string, string][] = [
  ["/synthetic/opportunities/", "Synthetic opportunity"],
  ["/synthetic/customers/", "Synthetic customer"],
  ["/synthetic/activity", "Synthetic activity"],
  ["/synthetic/opportunities", "Synthetic opportunities"],
  ["/synthetic/customers", "Synthetic customers"],
  ["/synthetic/insights", "Synthetic insights"],
  ["/synthetic/crm-updates", "Synthetic CRM updates"],
  ["/synthetic/status", "Synthetic system status"],
  ["/synthetic/timeline", "Synthetic timeline"],
  ["/synthetic-timeline", "Synthetic timeline"],
  ["/synthetic", "Synthetic today"],
  ["/real/email", "Email folder"],
  ["/real", "Real feed"],
  ["/live", "Live environment"],
  ["/deals/", "Opportunity"],
  ["/customers/", "Customer"],
  ["/briefing", "Daily Briefing"],
  ["/deals", "Opportunities"],
  ["/customers", "Customers"],
  ["/insights", "Insights"],
  ["/commitments", "Commitments"],
  ["/approvals", "CRM updates"],
  ["/forecast", "Forecast"],
  ["/files", "Files & Reports"],
  ["/activity", "Activity"],
  ["/status", "System status"],
  ["/integrations", "Integrations"],
  ["/settings", "Settings"],
];

function pageTitle(pathname: string): string {
  if (pathname === "/" || pathname === "/synthetic") return "Today";
  const match = TITLES.find(([prefix]) => pathname.startsWith(prefix));
  return match?.[1] ?? "Command Centre";
}

const FEEDS: { id: "synthetic" | "real"; label: string; path: string }[] = [
  { id: "synthetic", label: "Synthetic", path: "/" },
  { id: "real", label: "Real feed", path: "/real" },
];

export function AppShell() {
  const location = useLocation();
  const navigate = useNavigate();
  const environment = environmentFromPath(location.pathname);
  const metaApi = useApi<Meta>("/api/meta");
  const syntheticApi = useApi<SyntheticMeta>(environment === "synthetic" ? "/api/synthetic/meta" : null);
  const [open, setOpen] = useState(false);
  const workspace = useMemo<WorkspaceValue>(
    () => ({ meta: metaApi.data, reloadMeta: metaApi.reload }),
    [metaApi.data, metaApi.reload],
  );

  useEffect(() => {
    setOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    function refresh() {
      syntheticApi.reload();
    }
    window.addEventListener("synthetic-refresh", refresh);
    return () => window.removeEventListener("synthetic-refresh", refresh);
  }, [syntheticApi.reload]);

  useEffect(() => {
    document.title = `${pageTitle(location.pathname)} · Command Centre`;
  }, [location.pathname]);

  const banner =
    environment === "synthetic"
      ? syntheticApi.data?.disclaimer ??
        "Synthetic Sales Environment. Fictional HubSpot and Excel records only. Helios and live HubSpot data are not shown here."
      : environment === "real"
        ? "Real feed. Not connected. CRM connections are off, and no live customer data is shown. Synthetic data is not mixed in."
        : environment === "live"
          ? "Live environment. Live HubSpot context stays hidden unless every existing security gate passes."
          : metaApi.data?.disclaimer ??
            "Helios demo fixture. Outlook, Gong, HubSpot, Excel, and Calendly are not connected. No AI model is running.";

  return (
    <WorkspaceContext.Provider value={workspace}>
      <div className="min-h-screen bg-canvas text-ink">
        <a href="#content" className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-white focus:px-3 focus:py-2">
          Skip to content
        </a>
        <div className="hidden lg:fixed lg:inset-y-0 lg:flex lg:w-64">
          <Sidebar pending={metaApi.data?.counts.pending_approvals ?? 0} />
        </div>
        {open ? (
          <div className="fixed inset-0 z-40 lg:hidden">
            <button type="button" className="absolute inset-0 bg-navy-950/40" aria-label="Close menu" onClick={() => setOpen(false)} />
            <Sidebar pending={metaApi.data?.counts.pending_approvals ?? 0} onNavigate={() => setOpen(false)} className="relative z-10" />
          </div>
        ) : null}
        <div className="lg:pl-64">
          <header className="sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-line bg-white/95 px-4 backdrop-blur sm:px-6">
            <button
              type="button"
              className="grid h-10 w-10 place-items-center rounded-lg text-ink hover:bg-slate-100 lg:hidden"
              aria-label="Open menu"
              onClick={() => setOpen(true)}
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="text-sm font-semibold tracking-tight text-ink">{pageTitle(location.pathname)}</div>
            <div className="ml-auto flex items-center gap-2" role="group" aria-label="Data feed" data-testid="feed-toggle">
              {FEEDS.map((feed) => {
                const active = environment === feed.id || (feed.id === "synthetic" && environment === "helios");
                return (
                  <button
                    key={feed.id}
                    type="button"
                    data-testid={`feed-${feed.id}`}
                    className={
                      active
                        ? "h-10 rounded-lg bg-navy-700 px-3.5 text-sm font-medium text-white"
                        : "h-10 rounded-lg bg-white px-3.5 text-sm font-medium text-ink ring-1 ring-line hover:bg-slate-50"
                    }
                    onClick={() => navigate(feed.path)}
                  >
                    {feed.label}
                  </button>
                );
              })}
            </div>
            <div className="hidden text-sm text-muted sm:block">
              {environment === "real" ? "Not connected" : environment === "helios" ? metaApi.data?.user.name ?? "Alex Harrington" : environment === "synthetic" ? "Synthetic reviewer" : "Live gated"}
            </div>
          </header>
          <div
            className={
              environment === "synthetic"
                ? "border-b border-sky-200 bg-sky-50 px-4 py-2.5 text-[13px] leading-5 text-sky-950 sm:px-6"
                : environment === "real" || environment === "live"
                  ? "border-b border-slate-300 bg-slate-100 px-4 py-2.5 text-[13px] leading-5 text-slate-900 sm:px-6"
                  : "border-b border-amber-200 bg-amber-50 px-4 py-2.5 text-[13px] leading-5 text-amber-950 sm:px-6"
            }
            data-testid="demo-banner"
          >
            {banner}
            {environment === "synthetic" && syntheticApi.data ? (
              <span className="ml-2 font-medium">
                Synthetic date {syntheticApi.data.current_date}. Workbook {syntheticApi.data.workbook_version || "not loaded"}
                {syntheticApi.data.workbook_label ? ` · ${syntheticApi.data.workbook_label}` : ""}.
              </span>
            ) : null}
          </div>
          <main id="content" className="mx-auto w-full max-w-[1180px] px-4 py-8 sm:px-8">
            <Outlet />
          </main>
        </div>
      </div>
    </WorkspaceContext.Provider>
  );
}
