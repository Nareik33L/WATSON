import { Link } from "react-router-dom";
import { DataTable } from "@/components/DataTable";
import { FilterBar } from "@/components/FilterBar";
import { Button, Card, ErrorNote, Loading, PageHeader, StatusPill } from "@/components/ui";
import { withQuery } from "@/lib/api";
import { formatDate, gbp } from "@/lib/format";
import { useFilters } from "@/lib/filters";
import type { Deal } from "@/lib/types";
import { useApi } from "@/lib/useApi";

interface LiveOpportunity {
  id: string;
  name: string;
  stage: string;
  stage_label?: string;
  owner_name?: string;
  owner_status?: string;
  value: string;
  close_date: string;
  outstanding_action_status: string;
  coverage: string;
  last_record_update_at: string;
  last_customer_engagement_at: string;
  last_internal_activity_at: string;
  last_progression_at: string;
  evidence: { source_reference: string; deep_link: string };
}

interface LiveOpportunities {
  label: string;
  hidden?: boolean;
  reason?: string;
  items: LiveOpportunity[];
  count: number;
}

export function Deals() {
  const { query, params, setParams } = useFilters();
  const scope = params.get("scope") === "all" ? "all" : "open";
  const search = [query, scope === "all" ? "scope=all" : ""].filter(Boolean).join("&");
  const api = useApi<{ items: Deal[]; live?: LiveOpportunities }>(withQuery("/api/deals", search));

  function setScope(next: "open" | "all") {
    const copy = new URLSearchParams(params);
    if (next === "all") copy.set("scope", "all");
    else copy.delete("scope");
    setParams(copy, { replace: true });
  }

  return (
    <div>
      <PageHeader
        title="Opportunities"
        description="Helios demo deals stay labelled as demo. Live HubSpot context, when stored, is listed separately."
        actions={
          <div className="flex gap-2">
            <Button variant={scope === "open" ? "primary" : "secondary"} onClick={() => setScope("open")}>
              Open
            </Button>
            <Button variant={scope === "all" ? "primary" : "secondary"} onClick={() => setScope("all")}>
              All
            </Button>
          </div>
        }
      />
      <FilterBar />
      {api.data?.live ? (
        <Card className="mb-4">
          <h2 className="text-sm font-semibold">{api.data.live.label}</h2>
          <p className="mt-1 text-xs text-muted">These rows are live HubSpot context, not the Helios demo fixture.</p>
          {api.data.live.hidden ? (
            <p className="mt-3 text-sm text-muted">{api.data.live.reason ?? "Live HubSpot context is hidden because a security gate is invalid."}</p>
          ) : api.data.live.items.length === 0 ? (
            <p className="mt-3 text-sm text-muted">No live HubSpot opportunities are stored.</p>
          ) : (
            <ul className="mt-3 space-y-2 text-sm">
              {api.data.live.items.map((item) => (
                <li key={item.id} className="rounded-lg border border-line px-3 py-2">
                  <div className="font-medium">{item.name}</div>
                  <div className="text-xs text-muted">
                    {item.stage_label || item.stage || "unknown stage"} · {item.value} · close {item.close_date || "unknown"} · owner {item.owner_status === "unavailable" ? "unavailable" : item.owner_name || "unknown"} · {item.outstanding_action_status} · coverage {item.coverage}
                  </div>
                  <div className="text-xs text-muted">
                    Record update {item.last_record_update_at || "unknown"} · customer engagement {item.last_customer_engagement_at || "unknown"} · internal activity {item.last_internal_activity_at || "unknown"} · progression {item.last_progression_at || "unknown"} · {item.evidence.source_reference}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      ) : null}
      <h2 className="mb-2 text-sm font-semibold">Helios demo fixture</h2>
      <Card className="p-0">
        {api.loading && !api.data ? <Loading label="Loading deals…" /> : null}
        {api.error ? <div className="p-4"><ErrorNote message={api.error} onRetry={api.reload} /></div> : null}
        {api.data ? (
          <DataTable
            rows={api.data.items}
            empty="No deals match these filters."
            columns={[
              {
                key: "name",
                header: "Opportunity",
                sort: (row) => row.name,
                render: (row) => (
                  <div>
                    <Link to={`/deals/${row.id}?${params.toString()}`} className="font-medium text-accent hover:underline">
                      {row.name}
                    </Link>
                    <div className="text-xs text-muted">{row.customer_name}</div>
                  </div>
                ),
              },
              { key: "stage", header: "Stage", sort: (row) => row.stage, render: (row) => row.stage },
              { key: "value", header: "Value", sort: (row) => row.value, className: "text-right tabular-nums", render: (row) => gbp(row.value) },
              { key: "close", header: "Close", sort: (row) => row.close_date, render: (row) => formatDate(row.close_date) },
              { key: "health", header: "Health", sort: (row) => row.health, render: (row) => <StatusPill value={row.health} /> },
              { key: "momentum", header: "Momentum", sort: (row) => row.momentum, render: (row) => <StatusPill value={row.momentum} /> },
              { key: "crm", header: "CRM %", sort: (row) => row.crm_probability, className: "tabular-nums", render: (row) => `${row.crm_probability}%` },
              {
                key: "sim",
                header: "Simulated %",
                sort: (row) => row.simulated_probability ?? -1,
                className: "tabular-nums",
                render: (row) => (row.simulated_probability === null ? "—" : `${row.simulated_probability}%`),
              },
              { key: "owner", header: "Owner", sort: (row) => row.owner_name, render: (row) => row.owner_name },
              { key: "next", header: "Next step", render: (row) => <span className="block max-w-xs text-muted">{row.next_step}</span> },
            ]}
          />
        ) : null}
      </Card>
    </div>
  );
}
