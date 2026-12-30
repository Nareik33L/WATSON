import { useState } from "react";
import { Link } from "react-router-dom";
import { DataTable } from "@/components/DataTable";
import { SyntheticPage } from "@/components/synthetic/SyntheticChrome";
import { ErrorNote, Input, Loading } from "@/components/ui";
import { withQuery } from "@/lib/api";
import { money, type SyntheticShell } from "@/lib/synthetic";
import { useApi } from "@/lib/useApi";

interface CustomerRow {
  id: string;
  name: string;
  summary: string;
  coverage: string;
  source_system: string;
  excel_only: boolean;
  open_count: number;
  opportunity_count: number;
  pipeline: number;
}

interface CustomersPayload extends SyntheticShell {
  items: CustomerRow[];
}

export function SyntheticCustomersPage() {
  const [q, setQ] = useState("");
  const api = useApi<CustomersPayload>(withQuery("/api/synthetic/customers", q ? `q=${encodeURIComponent(q)}` : ""));
  if (api.loading && !api.data) return <Loading label="Loading synthetic customers…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "Synthetic customers could not be loaded."} onRetry={api.reload} />;
  return (
    <SyntheticPage
      title="Customers"
      description="Fictional companies from synthetic HubSpot, plus Excel-only companies that have no HubSpot record."
      shell={api.data}
      onReload={api.reload}
    >
      <div className="mt-5 max-w-sm">
        <Input aria-label="Search synthetic customers" placeholder="Search companies" value={q} onChange={(event) => setQ(event.target.value)} />
      </div>
      <div className="mt-5">
        <DataTable
          rows={api.data.items}
          empty="No synthetic customers match this search."
          columns={[
            { key: "name", header: "Company", sort: (row) => row.name, render: (row) => <Link to={`/synthetic/customers/${encodeURIComponent(row.id)}`} className="font-medium text-accent hover:underline">{row.name}</Link> },
            { key: "source", header: "Source", render: (row) => (row.excel_only ? "Excel only" : "Synthetic HubSpot") },
            { key: "open", header: "Open opportunities", sort: (row) => row.open_count, render: (row) => String(row.open_count) },
            { key: "pipeline", header: "Open pipeline", sort: (row) => row.pipeline, render: (row) => money(row.pipeline) },
            { key: "coverage", header: "Coverage", render: (row) => row.coverage },
          ]}
        />
      </div>
    </SyntheticPage>
  );
}
