import { Link, useParams } from "react-router-dom";
import { SyntheticPage } from "@/components/synthetic/SyntheticChrome";
import { Card, ErrorNote, Loading, Pill } from "@/components/ui";
import { formatWhen } from "@/lib/format";
import { matchTone, money, type SyntheticActivity, type SyntheticOpportunity, type SyntheticShell } from "@/lib/synthetic";
import { useApi } from "@/lib/useApi";

interface CustomerDetailPayload extends SyntheticShell {
  customer: { id: string; name: string; summary: string; coverage: string; excel_only: boolean; source_system: string };
  contacts: { id: string; name: string; role: string; deal_ref: string }[];
  opportunities: SyntheticOpportunity[];
  activity: SyntheticActivity[];
}

export function SyntheticCustomerDetailPage() {
  const { id } = useParams();
  const api = useApi<CustomerDetailPayload>(id ? `/api/synthetic/customers/${encodeURIComponent(decodeURIComponent(id))}` : null);
  if (api.loading && !api.data) return <Loading label="Loading the synthetic customer…" />;
  if (api.error || !api.data) return <ErrorNote message={api.error ?? "That synthetic customer is not in the loaded portfolio."} onRetry={api.reload} />;
  const data = api.data;
  return (
    <SyntheticPage
      title={data.customer.name}
      description={data.customer.summary}
      shell={data}
      onReload={api.reload}
    >
      <Link to="/synthetic/customers" className="mt-3 inline-block text-sm text-accent hover:underline">Back to synthetic customers</Link>
      <p className="mt-2 text-sm text-muted">
        {data.customer.excel_only ? "Excel-only company." : "Synthetic HubSpot company."} Coverage: {data.customer.coverage}.
      </p>
      <div className="mt-5 grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="text-sm font-semibold">Contacts</h2>
          {data.contacts.length ? (
            <ul className="mt-3 space-y-2 text-sm">
              {data.contacts.map((contact) => (
                <li key={contact.id}>
                  <div className="font-medium">{contact.name}</div>
                  <div className="text-xs text-muted">{contact.role} · {contact.deal_ref}</div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-muted">{data.customer.excel_only ? "No HubSpot contacts are stored for this Excel-only company." : "No contacts are stored."}</p>
          )}
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">Opportunities</h2>
          {data.opportunities.length ? (
            <ul className="mt-3 space-y-2 text-sm">
              {data.opportunities.map((item) => (
                <li key={item.id} className="flex flex-wrap items-center justify-between gap-2">
                  <Link to={`/synthetic/opportunities/${encodeURIComponent(item.id)}`} className="font-medium text-accent hover:underline">{item.name}</Link>
                  <span>{money(item.value)} · {item.stage}</span>
                  <Pill tone={matchTone(item.match_state)}>{item.match_state}</Pill>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-muted">No synthetic opportunities are stored for this company.</p>
          )}
        </Card>
      </div>
      <Card className="mt-5">
        <h2 className="text-sm font-semibold">Relevant activity</h2>
        {data.activity.length ? (
          <ul className="mt-3 space-y-2 text-sm">
            {data.activity.map((item) => (
              <li key={item.id}>
                <div className="font-medium">{item.summary}</div>
                <div className="text-xs text-muted">{item.measure_label} · {formatWhen(item.occurred_at)}</div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-sm text-muted">No related synthetic activity is stored.</p>
        )}
      </Card>
    </SyntheticPage>
  );
}
