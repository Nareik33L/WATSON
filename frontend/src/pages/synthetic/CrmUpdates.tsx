import { Link } from "react-router-dom";
import { SyntheticPage } from "@/components/synthetic/SyntheticChrome";
import { Card, ErrorNote, Loading, Pill } from "@/components/ui";
import type { SyntheticChange, SyntheticShell } from "@/lib/synthetic";
import { useApi } from "@/lib/useApi";

interface CrmPayload extends SyntheticShell {
  items: SyntheticChange[];
}

export function SyntheticCrmUpdatesPage() {
  const api = useApi<CrmPayload>("/api/synthetic/crm-updates");
  if (api.loading && !api.data) return <Loading label="Loading synthetic CRM updates…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "Synthetic CRM updates could not be loaded."} onRetry={api.reload} />;
  const hubspot = api.data.items.filter((item) => item.source_system === "synthetic_hubspot");
  const excel = api.data.items.filter((item) => item.source_system === "synthetic_excel");
  return (
    <SyntheticPage
      title="CRM updates"
      description="HubSpot and Excel record changes. These are source updates, not customer engagement."
      shell={api.data}
      onReload={api.reload}
    >
      <div className="mt-5 grid gap-4 lg:grid-cols-2">
        <ChangeCard title="Synthetic HubSpot record changes" items={hubspot} empty="No HubSpot record changes are stored for this synthetic date." />
        <ChangeCard title="Synthetic Excel record changes" items={excel} empty="No Excel record changes are stored for this synthetic date. Advance to workbook version 2 or 3 to see later spreadsheet changes." />
      </div>
    </SyntheticPage>
  );
}

function ChangeCard({ title, items, empty }: { title: string; items: SyntheticChange[]; empty: string }) {
  return (
    <Card>
      <h2 className="text-sm font-semibold tracking-tight text-ink">{title}</h2>
      {items.length ? (
        <ul className="mt-3 space-y-3 text-sm">
          {items.map((item) => (
            <li key={item.id}>
              <div className="flex flex-wrap items-center gap-2">
                <Link to={`/synthetic/opportunities/${item.opportunity_ref}`} className="font-medium text-accent hover:underline">{item.opportunity_name || item.opportunity_ref}</Link>
                <Pill tone="info">{item.source_label}</Pill>
              </div>
              <div>{item.field_name}: {item.previous_value || "blank"} → {item.current_value || "blank"}</div>
              <div className="text-xs text-muted">{item.changed_at}{item.workbook_version ? ` · workbook ${item.workbook_version}` : ""}</div>
              <div className="text-xs text-muted">{item.engagement_note}</div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-3 text-sm text-muted">{empty}</p>
      )}
    </Card>
  );
}
