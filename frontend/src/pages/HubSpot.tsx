import { useState } from "react";
import { Link } from "react-router-dom";
import { Button, Card, ErrorNote, Loading, Notice, PageHeader } from "@/components/ui";
import { sendJson } from "@/lib/api";
import { useApi } from "@/lib/useApi";

interface HubSpotDeal {
  id: string;
  name: string;
  stage: string;
  pipeline: string;
  amount: string;
  currency: string;
  close_date: string;
  forecast_category: string;
  owner_name: string;
  probability: string;
  companies: string[];
  contacts: string[];
  data_origin: string;
}

interface HubSpotPayload {
  connected: boolean;
  message: string;
  separate_from_demo: boolean;
  counts: { deals: number; companies: number; contacts: number; owners: number; stages: number; associations: number };
  companies: { id: string; name: string; domain: string; industry: string; owner_name: string; data_origin: string }[];
  contacts: { id: string; name: string; email: string; phone: string; title: string; company_name: string; companies: string[]; owner_name: string }[];
  deals: HubSpotDeal[];
  stages: { id: string; pipeline: string; label: string; probability: string }[];
  owners: { id: string; name: string; email: string }[];
}

export function HubSpotPage() {
  const api = useApi<HubSpotPayload>("/api/hubspot");
  const [banner, setBanner] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function refresh() {
    setBusy(true);
    setError("");
    try {
      const result = await sendJson<{ job: { message: string } }>("/api/integrations/hubspot/refresh", "POST");
      setBanner(result.job.message);
      api.reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Refresh failed.");
    } finally {
      setBusy(false);
    }
  }

  if (api.loading && !api.data) return <Loading label="Loading HubSpot…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "HubSpot could not be loaded."} onRetry={api.reload} />;
  const data = api.data;
  const tone = data.connected ? "good" : "warn";
  return (
    <div>
      <PageHeader
        title="HubSpot"
        description="Live CRM records copied onto this machine. The other pages stay the fictional Helios portfolio."
      />
      <div className="mb-4"><Notice tone={tone}>{data.message}</Notice></div>
      {banner ? <div className="mb-3"><Notice tone="good">{banner}</Notice></div> : null}
      {error ? <div className="mb-3"><ErrorNote message={error} /></div> : null}
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Button variant="primary" disabled={busy} onClick={() => void refresh()}>
          {busy ? "Refreshing…" : "Refresh from HubSpot"}
        </Button>
        <Link to="/settings" className="text-sm text-accent hover:underline">Token settings</Link>
        <span className="text-xs text-muted">
          {data.counts.deals} deals · {data.counts.companies} companies · {data.counts.contacts} contacts · {data.counts.associations} associations
        </span>
      </div>
      {!data.connected ? (
        <Card>
          <p className="text-sm text-ink">Save a private app token in Settings. The dashboard keeps working, and nothing is sent to HubSpot until you refresh.</p>
        </Card>
      ) : (
        <div className="space-y-4">
          <Card>
            <h2 className="text-sm font-semibold">Deals</h2>
            <RecordTable
              empty="No live deals stored yet."
              headers={["Deal", "Company", "Stage", "Value", "Close date", "Forecast", "Owner", "Contacts"]}
              rows={data.deals.map((deal) => [
                deal.name,
                deal.companies.join(", ") || "—",
                deal.stage || "—",
                money(deal.currency, deal.amount),
                deal.close_date || "—",
                deal.forecast_category || "—",
                deal.owner_name || "—",
                deal.contacts.join(", ") || "—",
              ])}
            />
          </Card>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <h2 className="text-sm font-semibold">Companies</h2>
              <RecordTable
                empty="No live companies stored yet."
                headers={["Company", "Domain", "Industry", "Owner"]}
                rows={data.companies.map((company) => [company.name, company.domain || "—", company.industry || "—", company.owner_name || "—"])}
              />
            </Card>
            <Card>
              <h2 className="text-sm font-semibold">Contacts</h2>
              <RecordTable
                empty="No live contacts stored yet."
                headers={["Contact", "Company", "Email", "Owner"]}
                rows={data.contacts.map((contact) => [
                  contact.name,
                  contact.companies.join(", ") || contact.company_name || "—",
                  contact.email || "—",
                  contact.owner_name || "—",
                ])}
              />
            </Card>
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <h2 className="text-sm font-semibold">Stages</h2>
              <RecordTable
                empty="No pipelines stored yet."
                headers={["Pipeline", "Stage", "Probability"]}
                rows={data.stages.map((stage) => [stage.pipeline, stage.label, stage.probability ? `${stage.probability}%` : "—"])}
              />
            </Card>
            <Card>
              <h2 className="text-sm font-semibold">Owners</h2>
              <RecordTable
                empty="No owners stored yet."
                headers={["Owner", "Email"]}
                rows={data.owners.map((owner) => [owner.name, owner.email || "—"])}
              />
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}

function money(currency: string, amount: string): string {
  if (!amount) return "—";
  return currency ? `${currency} ${amount}` : amount;
}

function RecordTable({ headers, rows, empty }: { headers: string[]; rows: string[][]; empty: string }) {
  if (rows.length === 0) return <p className="mt-3 text-sm text-muted">{empty}</p>;
  return (
    <div className="mt-3 overflow-x-auto">
      <table className="w-full min-w-[36rem] text-left text-sm">
        <thead>
          <tr className="border-b border-line text-xs text-muted">
            {headers.map((header) => <th key={header} className="py-2 pr-3 font-medium">{header}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index} className="border-b border-line/70">
              {row.map((cell, cellIndex) => <td key={cellIndex} className="py-2 pr-3 align-top">{cell}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
