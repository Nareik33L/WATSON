import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { DataTable } from "@/components/DataTable";
import { SyntheticPage } from "@/components/synthetic/SyntheticChrome";
import { Button, ErrorNote, Input, Loading, Pill, Select } from "@/components/ui";
import { withQuery } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { matchTone, money, type SyntheticOpportunity, type SyntheticShell } from "@/lib/synthetic";
import { useApi } from "@/lib/useApi";

interface OpportunitiesPayload extends SyntheticShell {
  items: SyntheticOpportunity[];
  filters: { stages: string[]; owners: string[]; match_states: string[] };
}

export function SyntheticOpportunitiesPage() {
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const scope = params.get("scope") === "all" ? "all" : "open";
  const query = useMemo(() => {
    const search = new URLSearchParams();
    if (q) search.set("q", q);
    if (params.get("stage")) search.set("stage", params.get("stage") ?? "");
    if (params.get("owner")) search.set("owner", params.get("owner") ?? "");
    if (params.get("match_state")) search.set("match_state", params.get("match_state") ?? "");
    if (params.get("source")) search.set("source", params.get("source") ?? "");
    search.set("scope", scope);
    return search.toString();
  }, [params, q, scope]);
  const api = useApi<OpportunitiesPayload>(withQuery("/api/synthetic/opportunities", query));
  if (api.loading && !api.data) return <Loading label="Loading synthetic opportunities…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "Synthetic opportunities could not be loaded."} onRetry={api.reload} />;
  const data = api.data;

  function setFilter(key: string, value: string) {
    const copy = new URLSearchParams(params);
    if (value) copy.set(key, value);
    else copy.delete(key);
    setParams(copy, { replace: true });
  }

  return (
    <SyntheticPage
      title="Opportunities"
      description="Fictional HubSpot deals and Excel opportunities. Matching warnings stay visible. Neither source is treated as automatically correct."
      shell={data}
      onReload={api.reload}
    >
      <div className="mt-4 flex flex-wrap gap-2">
        <Button variant={scope === "open" ? "primary" : "secondary"} onClick={() => setFilter("scope", "")}>Open</Button>
        <Button variant={scope === "all" ? "primary" : "secondary"} onClick={() => setFilter("scope", "all")}>All</Button>
        <Input aria-label="Search synthetic opportunities" placeholder="Search company or opportunity" value={q} onChange={(event) => setQ(event.target.value)} className="max-w-xs" />
        <Select aria-label="Stage" value={params.get("stage") ?? ""} onChange={(event) => setFilter("stage", event.target.value)}>
          <option value="">All stages</option>
          {data.filters.stages.map((stage) => <option key={stage} value={stage}>{stage}</option>)}
        </Select>
        <Select aria-label="Owner" value={params.get("owner") ?? ""} onChange={(event) => setFilter("owner", event.target.value)}>
          <option value="">All owners</option>
          {data.filters.owners.map((owner) => <option key={owner} value={owner}>{owner}</option>)}
        </Select>
        <Select aria-label="Match status" value={params.get("match_state") ?? ""} onChange={(event) => setFilter("match_state", event.target.value)}>
          <option value="">All match states</option>
          {data.filters.match_states.map((state) => <option key={state} value={state}>{state}</option>)}
        </Select>
        <Select aria-label="Source" value={params.get("source") ?? ""} onChange={(event) => setFilter("source", event.target.value)}>
          <option value="">All sources</option>
          <option value="hubspot">Has HubSpot</option>
          <option value="excel">Has Excel</option>
          <option value="hubspot_only">HubSpot only</option>
          <option value="excel_only">Excel only</option>
        </Select>
      </div>
      <div className="mt-4">
        <DataTable
          rows={data.items}
          empty="No synthetic opportunities match these filters."
          columns={[
            { key: "name", header: "Opportunity", sort: (row) => row.name, render: (row) => <Link to={`/synthetic/opportunities/${encodeURIComponent(row.id)}`} className="font-medium text-accent hover:underline">{row.name}</Link> },
            { key: "company", header: "Company", sort: (row) => row.company_name, render: (row) => row.customer_id ? <Link to={`/synthetic/customers/${encodeURIComponent(row.customer_id)}`} className="text-accent hover:underline">{row.company_name}</Link> : row.company_name },
            { key: "value", header: "Value", sort: (row) => Number(row.value) || 0, render: (row) => sourcePair(money(row.value), row.excel_value ? money(row.excel_value) : "", row.hubspot && row.excel && row.excel_value !== row.value) },
            { key: "stage", header: "Stage", sort: (row) => row.stage, render: (row) => sourcePair(row.stage || "—", row.excel_stage, row.hubspot && row.excel && row.excel_stage && row.excel_stage !== row.stage) },
            { key: "owner", header: "Owner", sort: (row) => row.owner, render: (row) => sourcePair(row.owner || "—", row.excel_owner, row.hubspot && row.excel && row.excel_owner && row.excel_owner !== row.owner) },
            { key: "close", header: "Close date", sort: (row) => row.close_date, render: (row) => sourcePair(formatDate(row.close_date), formatDate(row.excel_close_date), row.hubspot && row.excel && row.excel_close_date !== row.close_date) },
            { key: "source", header: "Sources", render: (row) => <span>{row.source_label}{row.excel_ref ? <span className="block text-xs text-muted">{row.excel_ref}</span> : null}</span> },
            { key: "match", header: "Match", render: (row) => <Pill tone={matchTone(row.match_state)}>{row.match_state}</Pill> },
          ]}
        />
      </div>
    </SyntheticPage>
  );
}

function sourcePair(primary: string, secondary: string, differs: boolean | string) {
  if (!differs) return primary;
  return (
    <span>
      <span className="block">HubSpot {primary}</span>
      <span className="block text-xs text-muted">Excel {secondary || "—"}</span>
    </span>
  );
}
