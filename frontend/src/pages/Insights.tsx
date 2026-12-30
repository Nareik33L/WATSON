import { Link } from "react-router-dom";
import { FilterBar } from "@/components/FilterBar";
import { Card, ErrorNote, Loading, PageHeader, StatusPill } from "@/components/ui";
import { withQuery } from "@/lib/api";
import { useFilters } from "@/lib/filters";
import type { Deal } from "@/lib/types";
import { useApi } from "@/lib/useApi";

interface OverviewPayload {
  attention: Deal[];
}

interface BriefingPayload {
  alerts: { id: string; urgency: string; label: string; summary: string; customer_name: string; opportunity_id: string; opportunity_name: string }[];
}

export function Insights() {
  const { query } = useFilters();
  const overview = useApi<OverviewPayload>(withQuery("/api/overview", query));
  const briefing = useApi<BriefingPayload>(withQuery("/api/briefing", query));
  if ((overview.loading && !overview.data) || (briefing.loading && !briefing.data)) {
    return <Loading label="Loading insights…" />;
  }
  if (overview.error || briefing.error || !overview.data || !briefing.data) {
    return <ErrorNote message={overview.error ?? briefing.error ?? "Insights could not be loaded."} onRetry={() => { overview.reload(); briefing.reload(); }} />;
  }
  return (
    <div>
      <PageHeader
        title="Insights"
        description="Helios demo fixture. Live risk monitoring starts after HubSpot is connected in a later phase. Missing live coverage is not treated as no activity."
      />
      <FilterBar />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="text-sm font-semibold">Needs attention</h2>
          <ul className="mt-3 divide-y divide-line">
            {overview.data.attention.length === 0 ? <li className="py-4 text-sm text-muted">Nothing in this demo view is flagged.</li> : null}
            {overview.data.attention.map((deal) => (
              <li key={deal.id} className="py-3">
                <Link to={`/deals/${deal.id}`} className="text-sm font-medium text-accent hover:underline">{deal.name}</Link>
                <p className="text-xs text-muted">{deal.customer_name}</p>
                <div className="mt-1 flex gap-1">
                  <StatusPill value={deal.health} />
                  <StatusPill value={deal.momentum} />
                </div>
                <p className="mt-1 text-sm text-ink">{deal.situation}</p>
              </li>
            ))}
          </ul>
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">Demo alerts</h2>
          <ul className="mt-3 divide-y divide-line">
            {briefing.data.alerts.map((alert) => (
              <li key={alert.id} className="py-3">
                <div className="flex items-center justify-between gap-2">
                  <Link to={`/deals/${alert.opportunity_id}`} className="text-sm font-medium text-accent hover:underline">{alert.opportunity_name}</Link>
                  <StatusPill value={alert.urgency === "high" ? "Overdue" : "Upcoming"} label={alert.label} />
                </div>
                <p className="mt-1 text-sm text-ink">{alert.summary}</p>
                <p className="text-xs text-muted">{alert.customer_name}</p>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </div>
  );
}
